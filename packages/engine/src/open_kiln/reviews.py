"""Persist human decisions before applying an external effect."""
from fastapi import HTTPException
from .storage import uid, now


def public_review(item):
    return {key: value for key, value in item.items() if not key.startswith('_')}


def needs_review(node):
    external_write = node['type'] == 'write_ontology' or (
        node['type'] == 'http' and node['config'].get('method') == 'POST')
    return external_write and node.get('execution_mode', 'draft_review') == 'draft_review'


def _record(store, w, kind, label, count, preview, **fields):
    item = {'id': uid(), 'kind': kind, 'label': label, 'status': 'pending',
            'created_at': now(), 'record_count': count, 'preview': preview, **fields}
    store.put('review', item, w)
    store.audit(w, 'review_requested', review_id=item['id'], kind=kind,
                record_count=count, run_id=item.get('run_id'))
    return public_review(item)


def request_action(store, w, action, spec, record):
    flow_version = None
    if action['kind'] == 'workflow':
        flow = store.get('workflow', action['config']['workflow_id'], w)
        flow_version = flow['version']
    return _record(store, w, 'action', action['name'], 1,
                   [{'record_id': spec.record_id, 'parameters': spec.parameters}],
                   action_kind=action['kind'], _action=action, _request=spec.model_dump(),
                   _record=record, _workflow_version=flow_version)


def request_node(store, w, node, rows, run_id):
    with store.lock:
        ref = store.write_snapshot(w, rows)
        target_revision = None
        type_version = None
        if node['type'] == 'write_ontology':
            typ = store.get('type', node['config']['object_type_id'], w)
            type_version = typ['version']
            target_revision = store.get('dataset', typ['dataset_id'], w)['revision_id']
        return _record(store, w, node['type'], node['label'], len(rows),
                       [{k: v for k, v in row.items() if k != '_lineage'} for row in rows[:3]],
                       node_id=node['id'], run_id=run_id, _node=node, _snapshot=ref,
                       _target_revision=target_revision, _type_version=type_version)


def decide(store, w, ident, approve, workflows, apply_action):
    # Claim before I/O. If the process stops during a remote write, a second
    # approval cannot repeat a side effect whose outcome is uncertain.
    with store.lock:
        item = store.get('review', ident, w)
        if item['status'] != 'pending':
            raise HTTPException(409, 'This review already has a decision.')
        item.update(status='applying' if approve else 'rejected', decided_at=now())
        store.put('review', item, w)
        store.audit(w, 'review_decision', review_id=ident, decision='approve' if approve else 'reject')
    if not approve:
        return public_review(item)
    try:
        if item['kind'] == 'action':
            apply_action(w, item)
        else:
            rows = store.snapshot_rows(w, item['_snapshot'])
            node = {**item['_node'], 'execution_mode': 'auto'}
            if item['kind'] == 'write_ontology':
                with store.lock:
                    typ = store.get('type', node['config']['object_type_id'], w)
                    if typ['version'] != item['_type_version'] or store.get('dataset', typ['dataset_id'], w)['revision_id'] != item['_target_revision']:
                        raise ValueError('Target data changed since draft creation. Generate a new draft.')
                    workflows.ontology.write(w, typ['id'], rows)
            else:
                workflows.execute_node(w, node, rows, {}, [])
        item['status'] = 'approved'
    except Exception as exc:
        item.update(status='failed', error=str(exc)[:500])
        raise
    finally:
        store.put('review', item, w)
        store.audit(w, 'review_result', review_id=ident, status=item['status'])
    return public_review(item)
