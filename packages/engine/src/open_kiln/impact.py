"""Read-only workflow previews using the same ingestion and ontology writes as a real run."""
import json
import time
from collections import Counter
from contextlib import nullcontext
from tempfile import TemporaryDirectory
import duckdb

from .ingestion import Ingestion, schema, schema_diff
from .jobs import check_cancelled
from .ontology import Ontology
from .reviews import needs_review
from .row_ops import ROW_TRANSFORMS
from .silver import deduplicate_rows
from .storage import Store, dumps


class PreviewStore:
    """Read through to the scoped store. All proposed revisions and metadata stay private to this request."""
    def __init__(self, base, save_rows, load_rows):
        self.base = base
        self.save_rows, self.load_rows = save_rows, load_rows
        self.lock = nullcontext()
        self.records = {}
        self.revisions = set()
        self.producer = {}

    def get(self, kind, ident, workspace=None):
        key = (workspace, kind, ident)
        return self.records[key] if key in self.records else self.base.get(kind, ident, workspace)

    def list(self, kind, workspace=''):
        items = {item['id']: item for item in self.base.list(kind, workspace)}
        items.update({ident: val for (w, k, ident), val in self.records.items() if k == kind and w == workspace})
        return list(items.values())

    def put_many(self, entries, workspace):
        self.records.update({(workspace, kind, item['id']): item for kind, item in entries})

    def write_revision(self, revision_id, rows):
        self.save_rows(revision_id, rows)
        self.revisions.add(revision_id)

    def rows(self, revision_id):
        if revision_id in self.revisions:
            return self.load_rows(revision_id)
        return self.base.rows(revision_id)

    def fork(self):
        return PreviewStore(self, self.save_rows, self.load_rows)


def _visible(row):
    return json.dumps({k: v for k, v in row.items() if k != '_lineage'}, sort_keys=True,
                      ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def row_changes(before, after, primary_key):
    if primary_key:
        def index(rows):
            return {str(row[primary_key]): _visible(row) for row in rows if row.get(primary_key) is not None}
        old, new = index(before), index(after)
        if len(old) == len(before) and len(new) == len(after):
            common = old.keys() & new.keys()
            changed = sum(old[key] != new[key] for key in common)
            return {'comparison': 'primary_key', 'added': len(new.keys() - old.keys()), 'modified': changed,
                    'removed': len(old.keys() - new.keys()), 'unchanged': len(common) - changed}
    old, new = Counter(map(_visible, before)), Counter(map(_visible, after))
    return {'comparison': 'row_multiset', 'added': (new-old).total(), 'modified': 0,
            'removed': (old-new).total(), 'unchanged': (old & new).total()}


def _target(store, w, node):
    cfg = node['config']
    typ = None
    if node['type'] == 'write_ontology':
        typ = store.get('type', cfg['object_type_id'], w)
        before = store.get('dataset', typ['dataset_id'], w)
        name, mode, kind = typ['name'], 'upsert', 'write_ontology'
    elif node['type'] == 'write_dataset' or (node['type'] == 'deduplicate' and cfg.get('quarantine_dataset_name')):
        quarantine = node['type'] == 'deduplicate'
        name = cfg['quarantine_dataset_name' if quarantine else 'dataset_name']
        mode, kind = ('replace', 'quarantine') if quarantine else (cfg.get('mode', 'replace'), 'write_dataset')
        matches = [item for item in store.list('dataset', w) if item['name'] == name]
        before = matches[0] if len(matches) == 1 else None
    else:
        return None, None, None
    prior = before['row_count'] if before else 0
    rev = before['revision_id'] if before else None
    return {'node_id': node['id'], 'kind': kind, 'name': name, 'mode': mode, 'requires_review': needs_review(node),
            'before_rows': prior, 'after_rows': None, 'base_revision_id': rev if rev not in store.revisions else None,
            'base_node_id': store.producer.get(rev),
            'status': 'unavailable', 'added': 0, 'modified': 0, 'removed': 0, 'unchanged': 0,
            'schema_diff': {'added': [], 'removed': [], 'changed': []}}, before, typ


def _apply(runner, w, node, rows, pinned, run_id, target, before, typ):
    store = runner.store
    if target['requires_review']:
        if not rows:
            target.update(status='exact', unchanged=target['before_rows'], after_rows=target['before_rows'])
            return
        # Calculate the proposal without exposing its effects to later nodes: approval happens after the run.
        store = store.fork()
        runner = _simulation(runner, store)
    if typ:
        result = runner.ontology.write(w, typ['id'], rows)
    else:
        quarantine = target['kind'] == 'quarantine'
        receipt = runner.materialize(w, node['id'], run_id, target['name'], rows, target['mode'],
                                     node['config'].get('primary_key'), protected_inputs=pinned if quarantine else ())
        result = store.get('dataset', receipt['dataset_id'], w)
    old_rows = store.rows(before['revision_id']) if before else []
    new_rows = store.rows(result['revision_id'])
    primary_key = result['primary_key']
    if typ:
        old_rows = runner.ontology.project(typ, old_rows)
        new_rows = runner.ontology.project(typ, new_rows)
        primary_key = typ['primary_key']
    target.update(**row_changes(old_rows, new_rows, primary_key), after_rows=len(new_rows),
                  schema_diff=result['schema_diff'], status='exact')
    store.producer[result['revision_id']] = node['id']


def _simulation(runner, store):
    ingestion = Ingestion(store)
    ontology = Ontology(store, ingestion)
    ingestion.validate_revision = ontology.validate_dataset_revision
    return type(runner)(store, ontology, None)


def _preview(runner, w, flow, ordered, run, store):
    pinned = run['_pinned_datasets']
    source = store.rows(run['input_revision_id'])
    runner = _simulation(runner, store)
    impact = {'status': 'exact', 'added': 0, 'modified': 0, 'removed': 0, 'unchanged': 0,
              'quarantined': 0, 'failed': 0, 'targets': [], 'issues': []}
    steps, outputs = [], {}
    blocked = None
    for node in ordered:
        check_cancelled()
        ident, kind, cfg = node['id'], node['type'], node['config']
        target, before, typ = _target(store, w, node)
        if target:
            impact['targets'].append(target)
        inputs = []
        if not blocked:
            inputs = [r for p in node['inputs'] for r in outputs[p]] if node['inputs'] else source
        step = {'node_id': ident, 'type': kind, 'label': node['label'], 'input': inputs, 'input_count': len(inputs),
                'output': [], 'output_count': 0, 'duration_ms': 0}
        steps.append(step)
        if not blocked and (kind == 'http' or kind.startswith('ai_')):
            blocked = f'{kind} requires external execution; preview stopped before this node.'
            impact['issues'].append({'node_id': ident, 'reason': blocked})
        if blocked:
            step.update(status='skipped', error=blocked)
            if target:
                target.update(reason=blocked, before_rows=None)
            continue
        started = time.perf_counter()
        affected = inputs
        try:
            if kind in ROW_TRANSFORMS:
                output = runner.execute_node(w, node, inputs, pinned, [], preview=True)
            elif kind == 'deduplicate':
                output, affected = deduplicate_rows(inputs, cfg)
            elif kind in ('write_dataset', 'write_ontology'):
                output = [] if target['requires_review'] else inputs
            else:
                raise ValueError(f'Unsupported preview node {kind}')
            if target:
                _apply(runner, w, node, affected, pinned, run['id'], target, before, typ)
                if target['kind'] == 'quarantine':
                    impact['quarantined'] += len(affected)
                else:
                    for key in ('added', 'modified', 'removed', 'unchanged'):
                        impact[key] += target[key]
            if len(output) > 100000:
                raise ValueError('Step exceeds 100,000 row output limit')
            output = [{**r, '_lineage': [*r.get('_lineage', []), {'run_id': run['id'], 'node_id': ident}]} for r in output]
            dumps(output)
            outputs[ident] = output
            step.update(status='completed', output=output, output_count=len(output), schema_diff=schema_diff(schema(inputs), schema(output)))
        except (ValueError, ArithmeticError, TypeError, IndexError, TimeoutError,
                duckdb.InvalidInputException, duckdb.ConversionException) as exc:
            reason = str(exc)[:1000]
            impact['failed'] += len(affected)
            impact['issues'].append({'node_id': ident, 'reason': reason})
            if target:
                target.update(status='failed', reason=reason, after_rows=target['before_rows'])
            step.update(status='failed', error=reason)
            if target and target['requires_review']:
                outputs[ident] = []
            else:
                blocked = f'Node {ident} failed: {reason}'
        step['duration_ms'] = round((time.perf_counter() - started) * 1000, 3)
    skipped = any(s['status'] == 'skipped' for s in steps)
    if skipped:
        known = impact['failed'] or any(t['status'] != 'unavailable' for t in impact['targets'])
        impact['status'] = 'partial' if known else 'unavailable'
    rows = outputs.get(ordered[-1]['id'], []) if ordered else source
    return {'steps': steps, 'rows': rows, 'impact': impact}


def preview_workflow(runner, w, flow):
    # Lock the planning snapshot in the same workspace scope as normal execution.
    with runner.store.lock:
        ordered = runner.validate(w, flow, check_network=False)
        run = runner.prepare(w, flow)
        writes = any(node['type'] in ('write_dataset', 'write_ontology') or
                     node['config'].get('quarantine_dataset_name') for node in ordered)
        if writes and isinstance(runner.store, Store):
            # The local engine's DuckDB infers column types and null-fills missing fields.
            # Exercise the actual persistence implementation in a disposable private database.
            with TemporaryDirectory(prefix='kiln-preview-') as path:
                scratch = Store(path)
                overlay = PreviewStore(runner.store, scratch.write_revision, scratch.rows)
                return _preview(runner, w, flow, ordered, run, overlay)
        # The hosted Parquet store preserves each JSON record verbatim.
        proposed = {}
        overlay = PreviewStore(runner.store, proposed.__setitem__, proposed.__getitem__)
        return _preview(runner, w, flow, ordered, run, overlay)
