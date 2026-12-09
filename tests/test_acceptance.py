"""End-to-end local API contract, with real DuckDB/SQLite and file uploads.

Catches broken workspace ownership, dropped provenance, unpinned replay, or an
action which appears successful without changing the persisted object.
"""
from fastapi.testclient import TestClient
from open_kiln.app import create_app


def test_operator_import_mapping_action_run_and_replay(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as client:
        base = '/api/v1'
        workspace = client.post(f'{base}/workspaces', json={'name': 'Acceptance'}).json()
        w = f'{base}/workspaces/{workspace["id"]}'
        imported = client.post(f'{w}/ingest/file', files={
            'file': ('invoices.csv', b'id,client,amount,status\n1,Acme,25,open\n2,Acme,75,open\n3,Bee,50,paid\n', 'text/csv')})
        assert imported.status_code < 300, imported.text
        dataset = imported.json()
        assert dataset['row_count'] == 3
        object_type = client.post(f'{w}/ontology/types', json={
            'name': 'Invoice', 'dataset_id': dataset['id'], 'primary_key': 'id',
            'properties': [
                {'name': 'id', 'source_column': 'id', 'type': 'integer', 'required': True},
                {'name': 'client', 'source_column': 'client', 'type': 'string'},
                {'name': 'amount', 'source_column': 'amount', 'type': 'number'},
                {'name': 'status', 'source_column': 'status', 'type': 'string'}]})
        assert object_type.status_code < 300, object_type.text
        t = object_type.json()['id']
        action = client.post(f'{w}/ontology/actions', json={
            'name': 'Mark paid', 'object_type_id': t, 'kind': 'update', 'execution_mode': 'auto',
            'config': {'allowed_properties': ['status']}})
        assert action.status_code < 300, action.text
        updated = client.post(f'{w}/actions/{action.json()["id"]}/execute',
                              json={'record_id': '1', 'parameters': {'status': 'paid'}})
        assert updated.status_code < 300, updated.text
        records = client.get(f'{w}/objects/{t}').json()['rows']
        assert next(r for r in records if str(r['id']) == '1')['status'] == 'paid'
        workflow = client.post(f'{w}/workflows', json={
            'name': 'Client totals', 'dataset_id': dataset['id'],
            'nodes': [{'id': 'totals', 'type': 'aggregate', 'label': 'Sum by client', 'inputs': [],
                       'config': {'group_by': ['client'], 'aggregations': [
                           {'column': 'amount', 'op': 'sum', 'as': 'total'}]}}]})
        assert workflow.status_code < 300, workflow.text
        result = client.post(f'{w}/workflows/{workflow.json()["id"]}/run?sync=true', json={})
        assert result.status_code < 300, result.text
        run = result.json()
        assert run['status'] == 'completed', run
        totals = {row['client']: row['total'] for row in run['steps'][-1]['output']}
        assert totals == {'Acme': 100, 'Bee': 50}
        assert all(row['_lineage'] for row in run['steps'][-1]['output'])
        changed = client.post(f'{w}/ingest/rows', json={
            'dataset_id': dataset['id'], 'name': 'invoices.csv', 'mode': 'replace',
            'rows': [{'id': 4, 'client': 'Changed', 'amount': 999, 'status': 'open'}]})
        assert changed.status_code < 300, changed.text
        replay = client.post(f'{w}/runs/{run["id"]}/replay?sync=true', json={})
        assert replay.status_code < 300, replay.text
        assert replay.json()['status'] == 'completed', replay.text
        replay_totals = {row['client']: row['total'] for row in replay.json()['steps'][-1]['output']}
        assert replay_totals == {'Acme': 100, 'Bee': 50}
        assert client.get(f'{w}/audit').json()


def test_workspace_boundaries_and_restart_persistence(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as client:
        a = client.post('/api/v1/workspaces', json={'name': 'A'}).json()['id']
        b = client.post('/api/v1/workspaces', json={'name': 'B'}).json()['id']
        dataset = client.post(f'/api/v1/workspaces/{a}/ingest/rows', json={
            'name': 'private', 'rows': [{'id': 1, 'value': 42}]}).json()
        assert client.get(f'/api/v1/workspaces/{b}/datasets/{dataset["id"]}').status_code == 404
    with TestClient(create_app(data_dir=tmp_path)) as reopened:
        response = reopened.get(f'/api/v1/workspaces/{a}/datasets/{dataset["id"]}')
        assert response.status_code == 200, response.text
        assert response.json()['rows'][0]['value'] == 42
