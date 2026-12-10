"""Validated deterministic DAG execution with immutable snapshots and replay."""
import copy
import json
import re
import time
import traceback
import platform
import duckdb
from collections import Counter
from uuid import NAMESPACE_URL, uuid5
from .silver import deduplicate_rows
from .row_ops import ROW_TRANSFORMS, filter_row, formula_tree, transform_rows
from .structured import output_validator
from .ingestion import schema, schema_diff
from .security import check_url, request_json
from .storage import now, uid, dumps
from .ai import AIError
from .jobs import JobCancelled, check_cancelled, failure
from .execution_context import mcp_workspace_context, workflow_ancestry, workflow_draft_only


def diff_rows(inputs, outputs):
    """Exact multiset difference of visible values, retaining duplicate counts."""
    def key(row):
        return json.dumps({k: v for k, v in row.items() if k != '_lineage'}, sort_keys=True, separators=(',', ':'))

    remaining = Counter(map(key, outputs))
    result = []
    for row in inputs:
        digest = key(row)
        if remaining[digest] > 0:
            remaining[digest] -= 1
        else:
            result.append({'change': 'input_only', 'row': row})
    for row in outputs:
        digest = key(row)
        if remaining[digest] > 0:
            remaining[digest] -= 1
            result.append({'change': 'output_only', 'row': row})
    return result


def token_usage(traces):
    """Sum newly executed provider calls using their native usage field names."""
    total = Counter(total_tokens=0, input_tokens=0, output_tokens=0)
    for trace in traces:
        if trace.get('replayed') or trace.get('cache_hit'):
            continue
        usage = trace.get('usage') or {}
        def count(*aliases):
            return next((usage[key] for key in aliases if type(usage.get(key)) is int and usage[key] >= 0), 0)
        incoming = count('input_tokens', 'prompt_tokens', 'promptTokenCount')
        outgoing = count('output_tokens', 'completion_tokens', 'candidatesTokenCount')
        total['input_tokens'] += incoming
        total['output_tokens'] += outgoing
        total['total_tokens'] += count('total_tokens', 'totalTokenCount') or incoming + outgoing
    return dict(total)


class Workflows:
    def __init__(self, store, ontology, ai):
        self.store, self.ontology, self.ai = store, ontology, ai

    def validate(self, w, spec, check_network=True):
        self.store.get('dataset', spec['dataset_id'], w)
        by_id = {n['id']: n for n in spec['nodes']}
        from .reviews import needs_review
        parents = {parent for node in spec['nodes'] for parent in node.get('inputs', [])}
        if any(needs_review(node) and node['id'] in parents for node in spec['nodes']):
            raise ValueError('A draft write must finish its branch because its approved output is unavailable during this run.')
        if len(by_id) != len(spec['nodes']):
            raise ValueError('Workflow node IDs must be unique')
        outputs = {n['config'].get('dataset_name') for n in spec['nodes'] if n['type'] == 'write_dataset'}
        if any(n['config'].get('quarantine_dataset_name') in outputs for n in spec['nodes']
               if n['type'] == 'deduplicate' and n['config'].get('quarantine_dataset_name')):
            raise ValueError('The quarantine dataset must be separate from workflow output datasets')
        ordered, visiting, done = [], set(), set()
        def visit(ident):
            if ident in visiting:
                raise ValueError('Workflow contains a cycle')
            if ident in done:
                return
            if ident not in by_id:
                raise ValueError('Workflow input references an unknown node')
            visiting.add(ident)
            node = by_id[ident]
            for parent in node['inputs']:
                visit(parent)
            cfg, typ = node['config'], node['type']
            if check_network:
                from .templates import UNBOUND_PROMPT, UNBOUND_URL
                if cfg.get('prompt') == UNBOUND_PROMPT or cfg.get('url') == UNBOUND_URL:
                    raise ValueError('Configure the imported endpoint or AI prompt before running this workflow.')
            required = {'filter': ['column', 'operator'], 'join': ['dataset_id', 'left_on', 'right_on', 'how'], 'aggregate': ['group_by', 'aggregations'], 'formula': ['column', 'expression'], 'regex': ['source_column', 'pattern', 'output_column'], 'deduplicate': ['key_columns'], 'write_dataset': ['dataset_name'], 'http': ['url', 'method', 'output_column'], 'write_ontology': ['object_type_id'], 'ai_extract': ['source_column', 'prompt', 'output_schema'], 'ai_enrich': ['source_column', 'prompt', 'output_schema'], 'ai_classify': ['source_column', 'prompt', 'labels', 'threshold']}
            if typ not in required or any(k not in cfg for k in required[typ]):
                raise ValueError(f'Invalid configuration for {typ}')
            if cfg.get('column') == '_lineage' or cfg.get('output_column') == '_lineage':
                raise ValueError('_lineage is engine-managed')
            if typ == 'formula':
                formula_tree(cfg['expression'])
            if typ == 'filter' and cfg['operator'] not in ('eq', 'ne', 'gt', 'gte', 'lt', 'lte', 'contains', 'is_null'):
                raise ValueError('Invalid filter operator')
            if typ == 'join':
                self.store.get('dataset', cfg['dataset_id'], w)
                if cfg['how'] not in ('left', 'inner'):
                    raise ValueError('Join must be left or inner')
            if typ == 'aggregate':
                if not isinstance(cfg['group_by'], list) or not isinstance(cfg['aggregations'], list) or any(a.get('op') not in ('sum', 'count', 'avg', 'min', 'max') or not a.get('as') or a.get('as') == '_lineage' for a in cfg['aggregations']):
                    raise ValueError('Invalid aggregate configuration')
            if typ == 'regex':
                if not isinstance(cfg['pattern'], str) or len(cfg['pattern']) > 1000 or re.search(r'\([^)]*[+*][^)]*\)[+*{]|\\[1-9]', cfg['pattern']):
                    raise ValueError('Regex pattern exceeds safety constraints')
                try:
                    re.compile(cfg['pattern'])
                except re.error:
                    raise ValueError('Invalid regex pattern') from None
            if typ == 'http':
                if check_network:
                    check_url(cfg['url'])
                if cfg['method'] not in ('GET', 'POST'):
                    raise ValueError('HTTP node permits GET or POST')
            if typ == 'write_ontology':
                self.store.get('type', cfg['object_type_id'], w)
            if typ in ('ai_extract', 'ai_enrich'):
                try:
                    output_validator(cfg['output_schema'])
                except Exception:
                    raise ValueError('Invalid AI JSON Schema') from None
                if cfg['output_schema'].get('type') != 'object' or '_lineage' in cfg['output_schema'].get('properties', {}):
                    raise ValueError('AI schema must describe an object without reserved _lineage')
            if typ == 'ai_enrich' and cfg.get('context_type_id'):
                self.store.get('type', cfg['context_type_id'], w)
            if typ == 'ai_classify' and (not cfg['labels'] or not all(isinstance(x, str) for x in cfg['labels']) or not 0 <= cfg['threshold'] <= 1):
                raise ValueError('Classification requires labels and a threshold between 0 and 1')
            visiting.remove(ident)
            done.add(ident)
            ordered.append(node)
        for ident in by_id:
            visit(ident)
        return ordered

    def materialize(self, w, node_id, run_id, name, rows, mode, primary_key=None, protected_inputs=()):
        # A repeated job delivery for one run/node must not append its rows twice.
        origin = {'id': uuid5(NAMESPACE_URL, dumps([w, run_id, node_id])).hex,
                  'run_id': run_id, 'node_id': node_id}
        with self.store.lock:
            try:
                return self.store.get('workflow_materialization', origin['id'], w)
            except KeyError:
                pass
            matches = [item for item in self.store.list('dataset', w) if item['name'] == name]
            if len(matches) > 1:
                raise ValueError(f'More than one dataset is named {name!r}; choose a unique target name')
            dataset_id = matches[0]['id'] if matches else None
            if dataset_id in protected_inputs:
                raise ValueError('The quarantine dataset must be separate from workflow input datasets')
            item = self.ontology.ingestion.ingest(
                w, name, rows, primary_key=primary_key, mode=mode, dataset_id=dataset_id,
                trusted=True, infer_primary_key=False, workflow_origin=origin)
            return {**origin, 'dataset_id': item['id'], 'revision_id': item['revision_id']}

    def execute_node(self, w, node, rows, pinned, ai_calls, fresh_ai=False, run_id=None,
                     *, preview=False, materializations=None):
        from .reviews import needs_review, request_node
        cfg, typ = node['config'], node['type']
        if needs_review(node):
            if rows:
                request_node(self.store, w, node, rows, run_id)
            return []
        if typ in ROW_TRANSFORMS:
            if typ == 'join':
                revision = pinned[cfg['dataset_id']]
                return transform_rows(typ, cfg, rows, self.store.rows(revision),
                                      self.store.get('revision', revision, w)['schema'])
            return transform_rows(typ, cfg, rows)
        if typ == 'deduplicate':
            kept, rejected = deduplicate_rows(rows, cfg)
            if cfg.get('quarantine_dataset_name') and not preview:
                receipt = self.materialize(w, node['id'], run_id, cfg['quarantine_dataset_name'],
                                           rejected, 'replace', protected_inputs=pinned)
                if materializations is not None:
                    materializations.append({**receipt, 'role': 'quarantine', 'input_rows': len(rejected)})
            return kept
        if typ == 'write_dataset':
            if not preview:
                receipt = self.materialize(w, node['id'], run_id, cfg['dataset_name'], rows,
                                           cfg.get('mode', 'replace'), cfg.get('primary_key'))
                if materializations is not None:
                    materializations.append({**receipt, 'role': 'output', 'input_rows': len(rows)})
            return rows
        if typ == 'http':
            out = []
            for row in rows:
                check_cancelled()
                body = {k: row.get(k) for k in cfg.get('body_columns', [])}
                data, content = request_json(cfg['url'], cfg['method'], body)
                result = json.loads(data) if 'json' in content else data.decode('utf-8')
                out.append({**row, cfg['output_column']: result})
            return out
        if typ == 'write_ontology':
            self.ontology.write(w, cfg['object_type_id'], rows)
            return rows
        if typ.startswith('ai_'):
            out = []
            for row in rows:
                check_cancelled()
                if cfg['source_column'] not in row:
                    raise ValueError('AI source column does not exist')
                context = {'row': {k: v for k, v in row.items() if k != '_lineage'}, 'source': row[cfg['source_column']]}
                if typ == 'ai_enrich' and cfg.get('context_type_id'):
                    linked = self.ontology.objects(w, cfg['context_type_id'])
                    prop = cfg.get('context_property')
                    context['ontology_context'] = [r for r in linked if not prop or r.get(prop) == row.get(prop)][:100]
                output_schema = cfg.get('output_schema')
                if typ == 'ai_classify':
                    output_schema = {'type': 'object', 'properties': {'classification': {'type': 'string', 'enum': cfg['labels']}, 'confidence': {'type': 'number', 'minimum': 0, 'maximum': 1}}, 'required': ['classification', 'confidence'], 'additionalProperties': False}
                try:
                    result, trace = self.ai.generate(w, cfg['prompt'], output_schema, context, force=fresh_ai)
                except AIError as exc:
                    exc.trace['input_lineage'] = row.get('_lineage', [])
                    ai_calls.append(exc.trace)
                    raise
                if typ == 'ai_classify':
                    result = {**result, 'needs_review': result['confidence'] < cfg['threshold']}
                trace['input_lineage'] = row.get('_lineage', [])
                ai_calls.append(trace)
                out.append({**row, **result})
            return out
        raise ValueError('Unknown workflow node type')

    def prepare(self, w, flow, replay=None, fresh=False, *, trigger_source=None, input_revisions=None):
        if replay:
            pinned = replay['_pinned_datasets']
        else:
            ids = {flow['dataset_id']} | {n['config']['dataset_id'] for n in flow['nodes'] if n['type'] == 'join'}
            with self.store.lock:
                pinned = {d: self.store.get('dataset', d, w)['revision_id'] for d in ids}
            if input_revisions:
                pinned.update(input_revisions)
        run = {
            'id': uid(), 'workspace_id': w, 'workflow_id': flow.get('id', 'preview'),
            'workflow_version': flow.get('version', 1), 'workflow_name': flow['name'],
            'trigger_source': trigger_source or ('mcp' if mcp_workspace_context.get() == w else 'manual'),
            'status': 'queued', 'queued_at': now(), 'started_at': None, 'finished_at': None,
            'input_revision_id': pinned[flow['dataset_id']], 'steps': [],
            '_workflow': copy.deepcopy(flow), '_pinned_datasets': pinned,
            'token_count': 0, 'cache_hit_count': 0, 'ai_call_count': 0,
        }
        run['runtime'] = {'engine_version': '0.1.0', 'python_version': platform.python_version(), 'duckdb_version': duckdb.__version__, 'platform': platform.platform()}
        if replay:
            run['replayed_from'] = replay['id']
            run['fresh'] = fresh
        return run

    def page(self, w, step, side, offset=0, limit=None):
        revision = step.get(side + '_revision_id')
        if revision:
            return self.store.snapshot_rows(w, revision, offset, limit), step[side + '_count']
        # Receipts written by v0.1 stored arrays directly.
        rows = diff_rows(step.get('input', []), step.get('output', [])) if side == 'diff' else step.get(side, [])
        return rows[offset:offset + limit if limit is not None else None], len(rows)

    def detail(self, run, full=False):
        public = {key: value for key, value in run.items() if not key.startswith('_')}
        public['steps'] = []
        if full and public['status'] == 'succeeded':
            public['status'] = 'completed'
        for step in run['steps']:
            view = dict(step)
            for side in ('input', 'output', 'ai_calls'):
                if side != 'ai_calls' or ('ai_calls' in step or step.get('ai_calls_count')):
                    view[side] = self.page(run['workspace_id'], step, side, limit=None if full else 5)[0]
            public['steps'].append(view)
        return public

    def run(self, w, flow, preview=False, replay=None, fresh=False, prepared=None):
        if preview:
            from .impact import preview_workflow
            return preview_workflow(self, w, flow)
        ancestors = (prepared or {}).get('_trigger_ancestry', workflow_ancestry.get())
        token = workflow_ancestry.set((*ancestors, flow['id']) if flow.get('id') else tuple(ancestors))
        review_token = workflow_draft_only.set(workflow_draft_only.get() or flow.get('_force_draft_only', False))
        try:
            return self._execute_run(w, flow, replay, fresh, prepared)
        finally:
            workflow_ancestry.reset(token)
            workflow_draft_only.reset(review_token)

    def _execute_run(self, w, flow, replay, fresh, prepared):
        check_cancelled()
        ordered = self.validate(w, flow, check_network=replay is None)
        run = copy.deepcopy(prepared) if prepared is not None else self.prepare(w, flow, replay, fresh)
        run.update(status='running', started_at=now())
        pinned = run['_pinned_datasets']
        source = self.store.rows(run['input_revision_id'])
        outputs = {}
        self.store.put('run', run, w)
        for node in ordered:
            inputs = copy.deepcopy([r for parent in node['inputs'] for r in outputs[parent]] if node['inputs'] else source)
            step = {'node_id': node['id'], 'type': node['type'], 'label': node['label'], 'status': 'running', 'input_count': len(inputs), 'output_count': 0, 'input': inputs, 'output': [], 'duration_ms': 0}
            started = time.perf_counter()
            try:
                check_cancelled()
                previous = next((s for s in replay['steps'] if s['node_id'] == node['id']), None) if replay else None
                writes_dataset = node['type'] == 'write_dataset' or (
                    node['type'] == 'deduplicate' and node['config'].get('quarantine_dataset_name'))
                if replay and not fresh and (writes_dataset or node['type'] in ('http', 'write_ontology') or node['type'].startswith('ai_')):
                    if not previous or previous['status'] != 'completed':
                        raise ValueError('Replay has no recorded successful output for this external step; choose fresh replay')
                    output = self.page(w, previous, 'output')[0]
                    if previous.get('ai_calls') or previous.get('ai_calls_count'):
                        step['ai_calls'] = [{**call, 'replayed': True} for call in self.page(w, previous, 'ai_calls')[0]]
                    step['side_effects_suppressed'] = True
                else:
                    calls = []
                    if node['type'].startswith('ai_'):
                        step['ai_calls'] = calls
                    materializations = []
                    output = self.execute_node(w, node, inputs, pinned, calls, fresh_ai=fresh, run_id=run['id'],
                                               materializations=materializations)
                    if materializations:
                        step['datasets_written'] = materializations
                    if calls:
                        step['ai_calls'] = calls
                if len(output) > 100000:
                    raise ValueError('Step exceeds 100,000 row output limit')
                output = [{**row, '_lineage': [*row.get('_lineage', []), {'run_id': run['id'], 'node_id': node['id']}]} for row in output]
                dumps(output)  # Non-finite or otherwise invalid JSON must fail the step before persistence.
                outputs[node['id']] = output
                step.update(status='completed', output=output, output_count=len(output), schema_diff=schema_diff(schema(inputs), schema(output)))
            except Exception as exc:
                error = failure(exc)
                status = 'cancelled' if isinstance(exc, JobCancelled) else 'failed'
                step.update(status=status, **error, traceback=''.join(traceback.format_exception(type(exc), exc, exc.__traceback__))[-8000:])
                run.update(status=status, **error)
            step['duration_ms'] = round((time.perf_counter() - started) * 1000, 3)
            traces = step.get('ai_calls', [])
            step['ai_call_count'] = sum(not t.get('replayed') for t in traces)
            step['cache_hit_count'] = sum(bool(t.get('cache_hit')) for t in traces if not t.get('replayed'))
            step['review_count'] = sum(row.get('needs_review') is True for row in step['output']) if node['type'] == 'ai_classify' else 0
            step['usage'] = token_usage(traces)
            run['ai_call_count'] += step['ai_call_count']
            run['cache_hit_count'] += step['cache_hit_count']
            run['token_count'] += step['usage']['total_tokens']
            step['diff'] = diff_rows(inputs, step['output'])
            for side in ('input', 'output', 'ai_calls', 'diff'):
                if side in step:
                    rows = step.pop(side)
                    step[side + '_count'] = len(rows)
                    if rows or side in ('input', 'output'):
                        step[side + '_revision_id'] = self.store.write_snapshot(w, rows)
            run['steps'].append(step)
            self.store.put('run', run, w)
            if run['status'] in ('failed','cancelled'):
                break
        if run['status'] == 'running':
            run['status'] = 'succeeded'
        run['finished_at'] = now()
        self.store.put('run', run, w)
        self.store.audit(w, 'workflow_run', run_id=run['id'], workflow_id=flow.get('id'), status=run['status'], replayed_from=run.get('replayed_from'))
        return run
