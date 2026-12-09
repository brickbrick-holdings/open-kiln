"""Exercise real API trust boundaries instead of checking implementation text."""
from fastapi.testclient import TestClient
from open_kiln.app import create_app


def test_configured_token_protects_workspace_data(tmp_path, monkeypatch):
    monkeypatch.setenv('OPEN_KILN_TOKEN', 'test-only-ephemeral-token')
    with TestClient(create_app(data_dir=tmp_path)) as client:
        assert client.get('/api/v1/health').status_code == 200
        assert client.get('/api/v1/workspaces').status_code == 401
        assert client.get('/api/v1/workspaces', headers={'Authorization': 'Bearer wrong'}).status_code == 401
        response = client.post('/api/v1/workspaces', json={'name': 'Authorized'},
                               headers={'Authorization': 'Bearer test-only-ephemeral-token'})
        assert response.status_code < 300, response.text


def test_foreign_origin_cannot_mutate_unauthenticated_local_engine(tmp_path, monkeypatch):
    monkeypatch.delenv('OPEN_KILN_TOKEN', raising=False)
    with TestClient(create_app(data_dir=tmp_path)) as client:
        response = client.post('/api/v1/workspaces', json={'name': 'Unwanted'},
                               headers={'Origin': 'https://untrusted.example'})
        assert response.status_code == 403, response.text
        assert client.get('/api/v1/workspaces').json() == []


def test_dataset_names_cannot_escape_managed_storage(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as client:
        workspace = client.post('/api/v1/workspaces', json={'name': 'Files'}).json()['id']
        response = client.post(f'/api/v1/workspaces/{workspace}/ingest/file', files={
            'file': ('../../outside.csv', b'id,value\n1,7\n', 'text/csv')})
        assert response.status_code < 300 or response.status_code in (400, 422)
        assert not (tmp_path.parent / 'outside.csv').exists()


def test_rebinding_host_cannot_self_authorize_local_mutations(tmp_path, monkeypatch):
    monkeypatch.delenv('OPEN_KILN_TOKEN', raising=False)
    with TestClient(create_app(data_dir=tmp_path)) as client:
        response = client.post('/api/v1/workspaces', json={'name': 'Rebound'},
                               headers={'Host': 'evil.example', 'Origin': 'http://evil.example'})
        assert response.status_code in (400, 403), response.text
        assert client.get('/api/v1/workspaces').json() == []
