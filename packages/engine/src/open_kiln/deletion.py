"""Delete current definitions while preserving historical revision references for replay."""
from fastapi import HTTPException, Response


def add_delete_routes(router, store):
    def require_idle(w):
        if any(item.get('status') == 'applying' for item in store.list('review', w)):
            raise HTTPException(409, 'Wait for the approved change to finish')
        for kind in ('run', 'job'):
            if any(item.get('status') in ('queued', 'running') for item in store.list(kind, w)):
                raise HTTPException(409, 'Wait for active work to finish or cancel the run')

    @router.delete('/workspaces/{w}', status_code=204)
    def delete_workspace(w: str):
        with store.lock:
            store.get('workspace', w)
            require_idle(w)
            store.delete_workspace(w)
        return Response(status_code=204)

    def references(w, kind, ident):
        direct = {'dataset': [('type', 'dataset_id'), ('workflow', 'dataset_id'), ('source', 'dataset_id')],
                  'type': [('action', 'object_type_id'), ('link', 'source_type_id'),
                           ('link', 'target_type_id'), ('view', 'object_type_id')]}
        for owner, key in direct.get(kind, ()):
            for item in store.list(owner, w):
                if item.get(key) == ident:
                    yield item.get('name', owner)
        if kind == 'workflow':
            for action in store.list('action', w):
                if action['config'].get('workflow_id') == ident:
                    yield action['name']
        if kind in ('dataset', 'type'):
            for flow in store.list('workflow', w):
                for node in flow['nodes']:
                    if ident in (node['config'].get('dataset_id'), node['config'].get('object_type_id'), node['config'].get('context_type_id')):
                        yield flow['name']

    def handler(kind):
        def remove(w: str, ident: str):
            with store.lock:
                store.get(kind, ident, w)
                require_idle(w)
                dependency = next(references(w, kind, ident), None)
                if dependency:
                    raise HTTPException(409, f'Remove the reference from {dependency} first')
                store.delete(kind, ident, w)
                store.audit(w, 'delete', kind=kind, resource_id=ident)
            return Response(status_code=204)
        return remove

    for path, kind in [('datasets', 'dataset'), ('sources', 'source'), ('ontology/types', 'type'),
                       ('ontology/links', 'link'), ('ontology/actions', 'action'), ('views', 'view'),
                       ('workflows', 'workflow')]:
        router.add_api_route('/workspaces/{w}/' + path + '/{ident}', handler(kind),
                             methods=['DELETE'], status_code=204, name='delete_' + kind)
