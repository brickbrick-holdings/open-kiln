"""Typed identity must stay stable across explorer, actions and ontology writes."""
from fastapi.testclient import TestClient
from open_kiln.app import create_app


def test_cast_primary_key_action_and_upsert_preserve_raw_record(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        w = client.post('/api/v1/workspaces', json={'name': 'Identity'}).json()['id']
        base = f'/api/v1/workspaces/{w}'
        data = client.post(base + '/ingest/rows', json={'name': 'Raw', 'primary_key': 'id', 'rows': [{'id': '01', 'amount': 5}]}).json()
        typ = client.post(base + '/ontology/types', json={'name': 'Item', 'dataset_id': data['id'], 'primary_key': 'id', 'properties': [{'name': 'id', 'source_column': 'id', 'type': 'integer'}, {'name': 'amount', 'source_column': 'amount', 'type': 'number'}]}).json()
        action = client.post(base + '/ontology/actions', json={'name': 'Set', 'object_type_id': typ['id'], 'kind': 'update', 'execution_mode': 'auto', 'config': {'allowed_properties': ['amount']}}).json()
        result = client.post(base + '/actions/' + action['id'] + '/execute', json={'record_id': '1', 'parameters': {'amount': 8}})
        assert result.status_code == 200, result.text
        source = client.post(base + '/ingest/rows', json={'name': 'Replacement', 'rows': [{'id': 1, 'amount': 12}]}).json()
        flow = client.post(base + '/workflows', json={'name': 'Write', 'dataset_id': source['id'], 'nodes': [{'id': 'write', 'type': 'write_ontology', 'execution_mode': 'auto', 'label': 'Upsert mapped identity', 'inputs': [], 'config': {'object_type_id': typ['id']}}]}).json()
        run = client.post(base + '/workflows/' + flow['id'] + '/run?sync=true', json={}).json()
        assert run['status'] == 'completed', run
        objects = client.get(base + '/objects/' + typ['id']).json()
        assert objects['total'] == 1 and objects['rows'][0]['amount'] == 12
        raw = client.get(base + '/datasets/' + data['id']).json()['rows']
        assert len(raw) == 1 and raw[0]['id'] == '01'
