"""Concurrent mutations must not drop accepted rows or bypass primary keys."""
from concurrent.futures import ThreadPoolExecutor
from fastapi.testclient import TestClient
from open_kiln.app import create_app


def test_concurrent_appends_preserve_every_successful_write(tmp_path):
    with TestClient(create_app(tmp_path)) as c:
        w = c.post('/api/v1/workspaces', json={'name': 'Concurrent'}).json()['id']
        base = f'/api/v1/workspaces/{w}'
        data = c.post(base + '/ingest/rows', json={'name': 'Events', 'rows': [{'id': 0}]}).json()
        def append(i):
            return c.post(base + '/ingest/rows', json={'name': 'Events', 'dataset_id': data['id'], 'mode': 'append', 'rows': [{'id': i}]})
        with ThreadPoolExecutor(max_workers=4) as pool:
            responses = list(pool.map(append, range(1, 5)))
        assert all(r.status_code == 200 for r in responses)
        result = c.get(base + '/datasets/' + data['id']).json()
        assert result['total'] == 5
        assert {r['id'] for r in result['rows']} == {0, 1, 2, 3, 4}


def test_alias_of_primary_source_column_cannot_mutate_identity(tmp_path):
    with TestClient(create_app(tmp_path)) as c:
        w = c.post('/api/v1/workspaces', json={'name': 'Aliasing'}).json()['id']
        base = f'/api/v1/workspaces/{w}'
        data = c.post(base + '/ingest/rows', json={'name': 'Events', 'rows': [{'id': 'stable'}]}).json()
        typ = c.post(base + '/ontology/types', json={'name': 'Event', 'dataset_id': data['id'], 'primary_key': 'id', 'properties': [{'name': 'id', 'source_column': 'id', 'type': 'string'}, {'name': 'alias', 'source_column': 'id', 'type': 'string'}]}).json()
        action = c.post(base + '/ontology/actions', json={'name': 'Rename alias', 'object_type_id': typ['id'], 'kind': 'update', 'execution_mode': 'auto', 'config': {'allowed_properties': ['alias']}}).json()
        result = c.post(base + '/actions/' + action['id'] + '/execute', json={'record_id': 'stable', 'parameters': {'alias': 'changed'}})
        assert result.status_code == 400, result.text
        records = c.get(base + '/objects/' + typ['id']).json()['rows']
        assert records[0]['id'] == 'stable'
