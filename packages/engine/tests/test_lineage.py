from graphlib import TopologicalSorter

from fastapi.testclient import TestClient

from open_kiln.app import create_app


def test_lineage_matches_real_writes_and_stays_workspace_scoped(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        def post(path, body):
            reply = client.post('/api/v1' + path, json=body)
            reply.raise_for_status()
            return reply.json()

        w = post('/workspaces', {'name': 'Lineage'})['id']
        base = '/workspaces/' + w
        initial = client.get('/api/v1' + base + '/lineage').json()
        assert [n['kind'] for n in initial['nodes']] == ['mcp_endpoint']
        data = post(base + '/ingest/rows', {'name': 'Bronze', 'rows': [{'id': 'a'}, {'id': 'b'}]})
        flow = post(base + '/workflows', {'name': 'Clean', 'dataset_id': data['id'], 'nodes': [
            {'id': 'write', 'label': 'Publish', 'type': 'write_dataset', 'inputs': [],
             'config': {'dataset_name': 'Silver', 'mode': 'replace'}}]})
        run = post(base + '/workflows/' + flow['id'] + '/run?sync=true', {})
        assert run['status'] == 'completed'
        silver = next(d for d in client.get('/api/v1' + base + '/datasets').json() if d['name'] == 'Silver')
        typ = post(base + '/ontology/types', {'name': 'Supplier', 'dataset_id': silver['id'], 'primary_key': 'id',
            'properties': [{'name': 'id', 'source_column': 'id', 'type': 'string'}]})
        post(base + '/views', {'name': 'Review', 'kind': 'review', 'object_type_id': typ['id'], 'config': {}})
        post(base + '/ontology/links', {'name': 'Related', 'source_type_id': typ['id'], 'target_type_id': typ['id'],
            'source_property': 'id', 'target_property': 'id', 'cardinality': '1:1'})
        post(base + '/sources', {'name': 'Intake', 'kind': 'webhook', 'config': {'secret_env': 'PRIVATE_LINEAGE_TEST'}})
        foreign = post('/workspaces', {'name': 'Other'})['id']
        secret = post('/workspaces/' + foreign + '/ingest/rows', {'name': 'Private', 'rows': [{'other': 'value'}]})

        response = client.get('/api/v1' + base + '/lineage')
        response.raise_for_status()
        graph = response.json()
        assert secret['id'] not in response.text and 'PRIVATE_LINEAGE_TEST' not in response.text
        assert {n['kind'] for n in graph['nodes']} == {'source','dataset','object_type','link_type','view','mcp_endpoint','workflow'}
        node = next(n for n in graph['nodes'] if n['entity_id'] == silver['id'])
        assert (node['layer'], node['row_count'], node['last_run']['id']) == ('Silver', 2, run['id'])
        assert any(e.get('revision_id') == silver['revision_id'] and e['source'] == 'workflow:' + flow['id']
                   and e['target'] == node['id'] for e in graph['edges'])
        assert any(e['source'] == node['id'] and e['target'] == 'object_type:' + typ['id'] for e in graph['edges'])
        assert client.get('/api/v1/workspaces/missing/lineage').status_code == 404

        # Define a feedback write to an existing input. Keep the real dependency
        # while allowing graph layouts to consume a strictly acyclic forward graph.
        post(base + '/workflows', {'name': 'Refresh', 'dataset_id': data['id'], 'nodes': [
            {'id': 'write', 'label': 'Refresh data', 'type': 'write_dataset', 'inputs': [],
             'config': {'dataset_name': 'Bronze', 'mode': 'replace'}}]})
        cycle = client.get('/api/v1' + base + '/lineage').json()
        assert any(e['target'] == 'dataset:' + data['id'] for e in cycle['feedback_edges'])
        topo = TopologicalSorter()
        for edge in cycle['edges']:
            topo.add(edge['target'], edge['source'])
        assert list(topo.static_order())
