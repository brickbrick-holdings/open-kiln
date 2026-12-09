"""Validated deterministic DAG execution with immutable snapshots and replay."""
import ast
import copy
import json
import operator
import re
import regex as bounded_regex
import time
import traceback
import platform
import duckdb
from collections import defaultdict
from jsonschema import Draft202012Validator
from .ingestion import schema, schema_diff
from .security import check_url, request_json
from .storage import now, uid, dumps
from .ai import AIError


OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv, ast.Mod: operator.mod, ast.Pow: operator.pow, ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Gt: operator.gt, ast.GtE: operator.ge, ast.Lt: operator.lt, ast.LtE: operator.le}


def formula_tree(expression):
    if not isinstance(expression, str) or len(expression) > 2000:
        raise ValueError('Formula must contain at most 2000 characters')
    try:
        tree = ast.parse(expression, mode='eval')
    except SyntaxError:
        raise ValueError('Invalid formula syntax') from None
    allowed = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.Compare, ast.Name, ast.Load, ast.Constant, ast.IfExp, ast.And, ast.Or, ast.Not, ast.USub, ast.UAdd, *OPS.keys())
    nodes = list(ast.walk(tree))
    if len(nodes) > 100 or any(not isinstance(node, allowed) for node in nodes):
        raise ValueError('Formula permits column names, arithmetic, comparisons and boolean expressions only')
    if any(isinstance(n, ast.Name) and n.id.startswith('_') for n in nodes):
        raise ValueError('Reserved formula names are forbidden')
    return tree.body


def calculate(node, row):
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        if node.id not in row:
            raise ValueError(f'Formula column {node.id} does not exist')
        return row[node.id]
    if isinstance(node, ast.BinOp):
        left, right = calculate(node.left, row), calculate(node.right, row)
        if not isinstance(left, (int, float)) or not isinstance(right, (int, float)):
            raise ValueError('Formula arithmetic operands must be numbers')
        if isinstance(node.op, ast.Pow) and (abs(right) > 10 or abs(left) > 1e12):
            raise ValueError('Formula exponent exceeds safety bound')
        return OPS[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp):
        value = calculate(node.operand, row)
        return not value if isinstance(node.op, ast.Not) else -value if isinstance(node.op, ast.USub) else +value
    if isinstance(node, ast.BoolOp):
        values = [bool(calculate(n, row)) for n in node.values]
        return all(values) if isinstance(node.op, ast.And) else any(values)
    if isinstance(node, ast.IfExp):
        return calculate(node.body if calculate(node.test, row) else node.orelse, row)
    if isinstance(node, ast.Compare):
        left = calculate(node.left, row)
        for op, right_node in zip(node.ops, node.comparators):
            right = calculate(right_node, row)
            if not OPS[type(op)](left, right):
                return False
            left = right
        return True
    raise ValueError('Unsupported formula expression')


def filter_row(row, cfg):
    col, op = cfg.get('column'), cfg.get('operator')
    if col not in row:
        raise ValueError(f'Filter column {col} does not exist')
    value, target = row[col], cfg.get('value')
    if op == 'is_null':
        return value is None
    if op == 'contains':
        return target in value if isinstance(value, (dict, list)) else str(target) in str(value) if value is not None else False
    ops = {'eq': operator.eq, 'ne': operator.ne, 'gt': operator.gt, 'gte': operator.ge, 'lt': operator.lt, 'lte': operator.le}
    if op not in ops:
        raise ValueError('Invalid filter operator')
    if value is None and op not in ('eq', 'ne'):
        return False
    return ops[op](value, target)


class Workflows:
    def __init__(self, store, ontology, ai):
        self.store, self.ontology, self.ai = store, ontology, ai

    def validate(self, w, spec, check_network=True):
        self.store.get('dataset', spec['dataset_id'], w)
        by_id = {n['id']: n for n in spec['nodes']}
        if len(by_id) != len(spec['nodes']):
            raise ValueError('Workflow node IDs must be unique')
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
            required = {'filter': ['column', 'operator'], 'join': ['dataset_id', 'left_on', 'right_on', 'how'], 'aggregate': ['group_by', 'aggregations'], 'formula': ['column', 'expression'], 'regex': ['source_column', 'pattern', 'output_column'], 'http': ['url', 'method', 'output_column'], 'write_ontology': ['object_type_id'], 'ai_extract': ['source_column', 'prompt', 'output_schema'], 'ai_enrich': ['source_column', 'prompt', 'output_schema'], 'ai_classify': ['source_column', 'prompt', 'labels', 'threshold']}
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
                    Draft202012Validator.check_schema(cfg['output_schema'])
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

    def execute_node(self, w, node, rows, pinned, ai_calls, fresh_ai=False):
        cfg, typ = node['config'], node['type']
        if typ == 'filter':
            return [r for r in rows if filter_row(r, cfg)]
        if typ == 'formula':
            tree = formula_tree(cfg['expression'])
            return [{**r, cfg['column']: calculate(tree, r)} for r in rows]
        if typ == 'regex':
            pattern = bounded_regex.compile(cfg['pattern'])
            out = []
            for row in rows:
                if cfg['source_column'] not in row:
                    raise ValueError('Regex source column does not exist')
                text = str(row.get(cfg['source_column']) or '')
                if len(text) > 100000:
                    raise ValueError('Regex input exceeds 100,000 character limit')
                match = pattern.search(text, timeout=.1)
                out.append({**row, cfg['output_column']: match.group(cfg.get('group', 0)) if match else None})
            return out
        if typ == 'join':
            right = self.store.rows(pinned[cfg['dataset_id']])
            right_schema = self.store.get('revision', pinned[cfg['dataset_id']], w)['schema']
            right_names = list(dict.fromkeys([c['name'] for c in right_schema] + [k for r in right for k in r if k != '_lineage']))
            used = {k for r in rows for k in r}
            right_map = {}
            for key in right_names:
                output_key = key
                if output_key in used:
                    output_key = key + '_right'
                    suffix = 2
                    while output_key in used:
                        output_key = key + '_right_' + str(suffix)
                        suffix += 1
                right_map[key] = output_key
                used.add(output_key)
            index = defaultdict(list)
            for r in right:
                if cfg['right_on'] not in r:
                    raise ValueError('Join right column does not exist')
                if r[cfg['right_on']] is not None:
                    index[str(r[cfg['right_on']])].append(r)
            out = []
            for left in rows:
                if cfg['left_on'] not in left:
                    raise ValueError('Join left column does not exist')
                matches = index.get(str(left[cfg['left_on']]), []) if left[cfg['left_on']] is not None else []
                if not matches and cfg['how'] == 'left':
                    out.append({**left, **{output_key: None for output_key in right_map.values()}})
                for r in matches:
                    merged = dict(left)
                    for key, output_key in right_map.items():
                        merged[output_key] = r.get(key)
                    merged['_lineage'] = left.get('_lineage', []) + r.get('_lineage', [])
                    out.append(merged)
                    if len(out) > 100000:
                        raise ValueError('Join exceeds 100,000 output rows')
            return out
        if typ == 'aggregate':
            groups = defaultdict(list)
            for row in rows:
                if any(col not in row for col in cfg['group_by']):
                    raise ValueError('Aggregate group column does not exist')
                groups[tuple(row[k] for k in cfg['group_by'])].append(row)
            if not rows and not cfg['group_by']:
                groups[()] = []
            out = []
            for key, group in groups.items():
                result = dict(zip(cfg['group_by'], key))
                for agg in cfg['aggregations']:
                    if agg['op'] == 'count':
                        value = len(group) if agg.get('column') in (None, '', '*') else sum(r.get(agg['column']) is not None for r in group)
                    else:
                        if any(agg['column'] not in r for r in group):
                            raise ValueError('Aggregate column does not exist')
                        values = [r[agg['column']] for r in group if r[agg['column']] is not None]
                        value = None if not values else sum(values) if agg['op'] == 'sum' else sum(values) / len(values) if agg['op'] == 'avg' else min(values) if agg['op'] == 'min' else max(values)
                    result[agg['as']] = value
                result['_lineage'] = [ref for r in group for ref in r.get('_lineage', [])]
                out.append(result)
            return out
        if typ == 'http':
            out = []
            for row in rows:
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

    def run(self, w, flow, preview=False, replay=None, fresh=False):
        ordered = self.validate(w, flow, check_network=replay is None)
        if replay:
            pinned = replay['_pinned_datasets']
        else:
            ids = {flow['dataset_id']} | {n['config']['dataset_id'] for n in ordered if n['type'] == 'join'}
            pinned = {d: self.store.get('dataset', d, w)['revision_id'] for d in ids}
        run = {'id': uid(), 'workspace_id': w, 'workflow_id': flow.get('id', 'preview'), 'workflow_version': flow.get('version', 1), 'status': 'running', 'started_at': now(), 'finished_at': None, 'input_revision_id': pinned[flow['dataset_id']], 'steps': [], '_workflow': copy.deepcopy(flow), '_pinned_datasets': pinned}
        run['runtime'] = {'engine_version': '0.1.0', 'python_version': platform.python_version(), 'duckdb_version': duckdb.__version__, 'platform': platform.platform()}
        if replay:
            run['replayed_from'] = replay['id']
            run['fresh'] = fresh
        source = self.store.rows(run['input_revision_id'])
        outputs = {}
        if not preview:
            self.store.put('run', run, w)
        for node in ordered:
            inputs = copy.deepcopy([r for parent in node['inputs'] for r in outputs[parent]] if node['inputs'] else source)
            step = {'node_id': node['id'], 'type': node['type'], 'label': node['label'], 'status': 'running', 'input_count': len(inputs), 'output_count': 0, 'input': inputs, 'output': [], 'duration_ms': 0}
            started = time.perf_counter()
            try:
                if preview and (node['type'] in ('http', 'write_ontology') or node['type'].startswith('ai_')):
                    raise ValueError(f'{node["type"]} requires an explicit real run; preview never invokes external services or mutations')
                previous = next((s for s in replay['steps'] if s['node_id'] == node['id']), None) if replay else None
                if replay and not fresh and (node['type'] in ('http', 'write_ontology') or node['type'].startswith('ai_')):
                    if not previous or previous['status'] != 'completed':
                        raise ValueError('Replay has no recorded successful output for this external step; choose fresh replay')
                    output = copy.deepcopy(previous['output'])
                    if previous.get('ai_calls'):
                        step['ai_calls'] = [{**call, 'replayed': True} for call in previous['ai_calls']]
                    step['side_effects_suppressed'] = True
                else:
                    calls = []
                    if node['type'].startswith('ai_'):
                        step['ai_calls'] = calls
                    output = self.execute_node(w, node, inputs, pinned, calls, fresh_ai=fresh)
                    if calls:
                        step['ai_calls'] = calls
                if len(output) > 100000:
                    raise ValueError('Step exceeds 100,000 row output limit')
                output = [{**row, '_lineage': [*row.get('_lineage', []), {'run_id': run['id'], 'node_id': node['id']}]} for row in output]
                dumps(output)  # Non-finite or otherwise invalid JSON must fail the step before persistence.
                outputs[node['id']] = output
                step.update(status='completed', output=output, output_count=len(output), schema_diff=schema_diff(schema(inputs), schema(output)))
            except Exception as exc:
                message = str(exc)[:1000]
                step.update(status='failed', error=message, traceback=''.join(traceback.format_exception(type(exc), exc, exc.__traceback__))[-8000:])
                run.update(status='failed', error=message)
            step['duration_ms'] = round((time.perf_counter() - started) * 1000, 3)
            run['steps'].append(step)
            if not preview:
                self.store.put('run', run, w)
            if run['status'] == 'failed':
                break
        if run['status'] == 'running':
            run['status'] = 'completed'
        run['finished_at'] = now()
        if not preview:
            self.store.put('run', run, w)
            self.store.audit(w, 'workflow_run', run_id=run['id'], workflow_id=flow.get('id'), status=run['status'], replayed_from=run.get('replayed_from'))
        if preview:
            if run['status'] == 'failed':
                raise ValueError(run['error'])
            return {'steps': run['steps'], 'rows': outputs.get(ordered[-1]['id'], source) if ordered else source}
        return run
