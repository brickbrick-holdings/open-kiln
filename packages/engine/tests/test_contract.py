"""Contract tests use temporary real SQLite/DuckDB files, never fixture runtimes."""
import io
import json

import pytest
from fastapi.testclient import TestClient

from open_kiln.app import create_app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.delenv("OPEN_KILN_TOKEN", raising=False)
    with TestClient(create_app(tmp_path)) as c:
        yield c


def post(c, path, body):
    response = c.post('/api/v1' + path, json=body)
    assert response.status_code == 200, response.text
    return response.json()


def workspace(c):
    return post(c, '/workspaces', {'name': 'Contract workspace'})['id']


def dataset(c, w, rows, **extra):
    return post(c, f'/workspaces/{w}/ingest/rows', {'name': 'Invoices', 'rows': rows, **extra})


def test_upload_revisions_upsert_and_persistence(client, tmp_path):
    w = workspace(client)
    r = client.post(f'/api/v1/workspaces/{w}/ingest/file', files={'file': ('invoices.csv', b'id,amount\na,10\nb,20\n', 'text/csv')})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d['row_count'] == 2 and d['primary_key'] == 'id'
    updated = dataset(client, w, [{'id': 'a', 'amount': 30}], dataset_id=d['id'], primary_key='id', mode='upsert')
    assert updated['row_count'] == 2 and updated['revision_id'] != d['revision_id']
    page = client.get(f'/api/v1/workspaces/{w}/datasets/{d["id"]}').json()
    assert sorted(x['amount'] for x in page['rows']) == [20, 30]
    assert all(x['_lineage'] for x in page['rows'])
    assert len(client.get(f'/api/v1/workspaces/{w}/datasets/{d["id"]}/revisions').json()) == 2
    with TestClient(create_app(tmp_path)) as reopened:
        assert reopened.get(f'/api/v1/workspaces/{w}/datasets').json()[0]['row_count'] == 2
    alien = workspace(client)
    assert client.get(f'/api/v1/workspaces/{alien}/datasets/{d["id"]}').status_code == 404


def test_ontology_actions_links_and_operator_views(client):
    w = workspace(client)
    d = dataset(client, w, [{'id': 'a', 'client': 'Acme', 'amount': 20}, {'id': 'b', 'client': 'Acme', 'amount': 50}])
    typ = post(client, f'/workspaces/{w}/ontology/types', {'name': 'Invoice', 'dataset_id': d['id'], 'primary_key': 'id', 'properties': [{'name': 'id', 'source_column': 'id', 'type': 'string', 'required': True}, {'name': 'client', 'source_column': 'client', 'type': 'string'}, {'name': 'amount', 'source_column': 'amount', 'type': 'number'}]})
    post(client, f'/workspaces/{w}/ontology/links', {'name': 'Same client', 'source_type_id': typ['id'], 'target_type_id': typ['id'], 'source_property': 'client', 'target_property': 'client', 'cardinality': 'M:N', 'match': 'fuzzy', 'threshold': .8})
    linked = client.get(f'/api/v1/workspaces/{w}/objects/{typ["id"]}/a/links').json()
    assert len(linked[0]['rows']) == 2
    act = post(client, f'/workspaces/{w}/ontology/actions', {'name': 'Adjust', 'object_type_id': typ['id'], 'kind': 'update', 'execution_mode': 'auto', 'config': {'allowed_properties': ['amount']}})
    receipt = post(client, f'/workspaces/{w}/actions/{act["id"]}/execute', {'record_id': 'a', 'parameters': {'amount': 40}})
    assert receipt['status'] == 'completed'
    bad = client.post(f'/api/v1/workspaces/{w}/actions/{act["id"]}/execute', json={'record_id': 'a', 'parameters': {'client': 'Other'}})
    assert bad.status_code == 400
    view = post(client, f'/workspaces/{w}/views', {'name': 'Queue', 'object_type_id': typ['id'], 'kind': 'table', 'config': {'filters': [{'column': 'amount', 'operator': 'gt', 'value': 45}]}})
    assert client.get(f'/api/v1/workspaces/{w}/views/{view["id"]}/rows').json()['total'] == 1
    assert client.get(f'/api/v1/workspaces/{w}/audit').json()


def test_dag_snapshot_replay_and_unsafe_formula(client):
    w = workspace(client)
    d = dataset(client, w, [{'id': 'a', 'amount': 10, 'client': 'A'}, {'id': 'b', 'amount': 30, 'client': 'A'}])
    spec = {'name': 'Sum', 'dataset_id': d['id'], 'nodes': [{'id': 'f', 'label': 'Keep', 'type': 'filter', 'inputs': [], 'config': {'column': 'amount', 'operator': 'gt', 'value': 15}}, {'id': 'n', 'label': 'Double', 'type': 'formula', 'inputs': ['f'], 'config': {'column': 'double', 'expression': 'amount * 2'}}, {'id': 'a', 'label': 'Sum', 'type': 'aggregate', 'inputs': ['n'], 'config': {'group_by': ['client'], 'aggregations': [{'column': 'double', 'op': 'sum', 'as': 'total'}]}}]}
    flow = post(client, f'/workspaces/{w}/workflows', spec)
    run = post(client, f'/workspaces/{w}/workflows/{flow["id"]}/run?sync=true', {})
    assert run['status'] == 'completed' and run['steps'][-1]['output'][0]['total'] == 60
    dataset(client, w, [{'id': 'c', 'amount': 999, 'client': 'A'}], dataset_id=d['id'])
    replay = post(client, f'/workspaces/{w}/runs/{run["id"]}/replay?sync=true', {})
    assert replay['input_revision_id'] == run['input_revision_id']
    assert replay['steps'][-1]['output'][0]['total'] == 60
    spec['nodes'][1]['config']['expression'] = "__import__('os').system('echo unsafe')"
    bad = client.post(f'/api/v1/workspaces/{w}/workflows/preview', json=spec)
    assert bad.status_code == 400
    spec['nodes'][0]['inputs'] = ['a']
    assert client.post(f'/api/v1/workspaces/{w}/workflows', json=spec).status_code == 400


def test_explicit_seed_is_idempotent_and_provider_failure_visible(client):
    w = workspace(client)
    assert client.get(f'/api/v1/workspaces/{w}/datasets').json() == []
    seeded = post(client, f'/workspaces/{w}/seed', {})
    assert len(seeded['datasets']) >= 2 and seeded['object_types'] and seeded['workflows']
    assert len(post(client, f'/workspaces/{w}/seed', {})['datasets']) == len(seeded['datasets'])
    response = client.put('/api/v1/settings/ai', json={'provider': 'local', 'base_url': 'http://127.0.0.1:1/v1', 'model': 'absent'})
    assert response.status_code == 200
    r = client.post(f'/api/v1/workspaces/{w}/workflows/compile', json={'prompt': 'classify notes', 'dataset_id': seeded['datasets'][0]['id']})
    assert r.status_code == 400 and 'detail' in r.json()


def test_authentication_and_provenance_protection(tmp_path, monkeypatch):
    monkeypatch.setenv('OPEN_KILN_TOKEN', 'test-session-token')
    with TestClient(create_app(tmp_path)) as c:
        assert c.get('/api/v1/health').status_code == 200
        assert c.get('/api/v1/workspaces').status_code == 401
        c.headers['Authorization'] = 'Bearer test-session-token'
        w = workspace(c)
        assert c.post(f'/api/v1/workspaces/{w}/ingest/rows', json={'name': 'bad', 'rows': [{'id': 1, '_lineage': ['forged']}]}).status_code == 400
