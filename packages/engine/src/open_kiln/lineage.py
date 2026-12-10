"""Workspace-scoped resource dependencies and materialization receipts."""
from collections import defaultdict


def workspace_lineage(store, w):
    with store.lock:
        store.get('workspace', w)
        records = {kind: store.list(kind, w) for kind in
                   ('source', 'dataset', 'workflow', 'type', 'link', 'view', 'action',
                    'run', 'workflow_materialization')}
    nodes = {}
    edges = {}
    feedback = {}
    downstream = defaultdict(set)
    names = defaultdict(list)

    def add(kind, row, **metadata):
        key = f"{kind}:{row['id']}"
        nodes[key] = {'id': key, 'entity_id': row['id'], 'kind': kind,
                      'name': row['name'], **metadata}
        return key

    def connect(source, target, relation, **evidence):
        if source not in nodes or target not in nodes:
            return
        key = (source, target, relation)
        if key in edges or key in feedback:
            (edges.get(key) or feedback[key]).update(evidence)
            return
        # Resource-level feedback occurs when a workflow revises its own input.
        # Preserve the dependency separately so the layout graph remains a DAG.
        seen = set()
        pending = [target]
        while pending:
            current = pending.pop()
            if current == source:
                break
            if current not in seen:
                seen.add(current)
                pending.extend(downstream[current] - seen)
        else:
            downstream[source].add(target)
            edges[key] = {'source': source, 'target': target, 'relation': relation, **evidence}
            return
        feedback[key] = {'source': source, 'target': target, 'relation': relation, **evidence}

    for source in records['source']:
        add('source', source, connector=source.get('kind'), last_sync_at=source.get('last_sync_at'),
            row_count=(source.get('sync_state') or {}).get('row_count'))
    for data in records['dataset']:
        names[data['name']].append(data['id'])
        add('dataset', data, row_count=data['row_count'], revision_id=data['revision_id'], layer='Bronze')
    for flow in records['workflow']:
        add('workflow', flow, version=flow.get('version'))
    for typ in records['type']:
        data = nodes.get('dataset:' + typ['dataset_id'], {})
        add('object_type', typ, row_count=data.get('row_count'))
    for link in records['link']:
        add('link_type', link, cardinality=link.get('cardinality'))
    for view in records['view']:
        add('view', view, layout=view.get('kind'))
    endpoint = add('mcp_endpoint', {'id': w, 'name': 'Workspace MCP endpoint'})

    for source in records['source']:
        if source.get('dataset_id'):
            connect('source:' + source['id'], 'dataset:' + source['dataset_id'], 'syncs into')
    for typ in records['type']:
        connect('dataset:' + typ['dataset_id'], 'object_type:' + typ['id'], 'maps to')
    for link in records['link']:
        for side in ('source', 'target'):
            connect('object_type:' + link[side + '_type_id'], 'link_type:' + link['id'], side + ' type')
    for view in records['view']:
        connect('object_type:' + view['object_type_id'], 'view:' + view['id'], 'powers view')
    for flow in records['workflow']:
        target = 'workflow:' + flow['id']
        connect('dataset:' + flow['dataset_id'], target, 'input')
        for node in flow['nodes']:
            cfg = node['config']
            if node['type'] == 'join':
                connect('dataset:' + cfg['dataset_id'], target, 'joined input')
            if node['type'] == 'ai_enrich' and cfg.get('context_type_id'):
                connect('object_type:' + cfg['context_type_id'], target, 'AI context')
    backing = {t['id']: t['dataset_id'] for t in records['type']}
    for flow in records['workflow']:
        source = 'workflow:' + flow['id']
        for node in flow['nodes']:
            cfg = node['config']
            if node['type'] == 'write_ontology':
                connect(source, 'object_type:' + cfg['object_type_id'], 'writes objects')
                if cfg['object_type_id'] in backing:
                    connect(source, 'dataset:' + backing[cfg['object_type_id']], 'updates backing dataset')
            elif node['type'] in ('write_dataset', 'deduplicate'):
                name = cfg.get('dataset_name') if node['type'] == 'write_dataset' else cfg.get('quarantine_dataset_name')
                matches = names.get(name, [])
                if len(matches) == 1:
                    connect(source, 'dataset:' + matches[0], 'writes dataset' if node['type'] == 'write_dataset'
                            else 'quarantines into', configured=True)
    for action in records['action']:
        if action.get('kind') == 'workflow':
            connect('object_type:' + action['object_type_id'], 'workflow:' + action['config']['workflow_id'],
                    'invokes via action')

    runs = {run['id']: run for run in records['run']}
    def run_time(run):
        return run.get('queued_at') or run.get('started_at') or run.get('created_at') or ''

    def stamp_run(node, run):
        if not node.get('last_run') or node['last_run']['at'] < run_time(run):
            node['last_run'] = {'id': run['id'], 'status': run['status'], 'at': run_time(run)}

    for run in runs.values():
        flow = nodes.get('workflow:' + run['workflow_id'])
        if flow:
            stamp_run(flow, run)
    for receipt in records['workflow_materialization']:
        run = runs.get(receipt['run_id'])
        data_id = 'dataset:' + receipt['dataset_id']
        if not run or data_id not in nodes:
            continue
        spec = next((n for n in run.get('_workflow', {}).get('nodes', [])
                     if n['id'] == receipt['node_id']), {})
        quarantine = spec.get('type') == 'deduplicate'
        if nodes[data_id]['revision_id'] == receipt['revision_id']:
            nodes[data_id]['layer'] = 'Quarantine' if quarantine else 'Silver'
        stamp_run(nodes[data_id], run)
        connect('workflow:' + run['workflow_id'], data_id, 'quarantines into' if quarantine else 'writes dataset',
                run_id=run['id'], revision_id=receipt['revision_id'])

    for key, node in nodes.items():
        if node['kind'] in ('dataset', 'object_type', 'link_type', 'workflow') or node.get('layout') == 'review':
            connect(key, endpoint, 'available via MCP')
    return {'nodes': list(nodes.values()), 'edges': list(edges.values()), 'feedback_edges': list(feedback.values())}
