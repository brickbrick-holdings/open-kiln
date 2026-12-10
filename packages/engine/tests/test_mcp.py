"""Protocol integration against a real local engine and a real stdio subprocess."""
import asyncio
from contextlib import asynccontextmanager
import json
import socket
import sys
import threading
import time

import httpx
import httpx2
import pytest
import uvicorn
from mcp import Client, StdioServerParameters
from mcp.client.streamable_http import streamable_http_client
from open_kiln.app import create_app


@pytest.fixture
def engine(tmp_path, monkeypatch):
    token = 'test-mcp-token'
    monkeypatch.setenv('OPEN_KILN_TOKEN', token)
    app = create_app(tmp_path)
    sock = socket.socket()
    sock.bind(('127.0.0.1', 0))
    address = f'http://127.0.0.1:{sock.getsockname()[1]}'
    srv = uvicorn.Server(uvicorn.Config(app, log_level='error'))
    worker = threading.Thread(target=srv.run, kwargs={'sockets': [sock]}, daemon=True)
    worker.start()
    try:
        deadline = time.monotonic() + 10
        while not srv.started and time.monotonic() < deadline:
            time.sleep(.01)
        assert srv.started
        with httpx.Client(base_url=address + '/api/v1', headers={'Authorization': 'Bearer ' + token}) as rest:
            workspace = rest.post('/workspaces', json={'name': 'MCP fixture'}).json()['id']
            seed = rest.post('/workspaces/' + workspace + '/seed')
            seed.raise_for_status()
            yield address, rest, workspace, seed.json(), token
    finally:
        srv.should_exit = True
        worker.join(10)
        sock.close()
        assert not worker.is_alive()


@asynccontextmanager
async def http_client(url, token, mode='auto'):
    async with httpx2.AsyncClient(headers={'Authorization': 'Bearer ' + token}) as session:
        async with Client(streamable_http_client(url, http_client=session), mode=mode, read_timeout_seconds=10) as client:
            yield client


def unpack(result):
    assert not result.is_error, result.content
    return json.loads(result.content[0].text)


def test_http_mcp_business_queries_jobs_scope_and_audit(engine):
    address, rest, workspace, seed, token = engine
    other = rest.post('/workspaces', json={'name': 'Other workspace'}).json()['id']
    url = f'{address}/mcp?workspace={workspace}'
    assert httpx.post(url, json={}).status_code == 401
    assert httpx.get(url, headers={'Authorization': f'Bearer {token}', 'Origin': 'https://invalid.example'}).status_code == 403

    async def check():
        async with http_client(url, token) as client:
            names = {t.name for t in (await client.list_tools()).tools}
            assert names == {'list_object_types', 'query_objects', 'get_object_with_links', 'list_datasets',
                             'preview_dataset_schema', 'list_workflows', 'run_workflow', 'get_run_status',
                             'list_review_queue', 'execute_action'}
            resources = await client.list_resources()
            assert len(resources.resources) == 4
            data = json.loads((await client.read_resource('kiln://workspace/datasets')).contents[0].text)
            assert data['total'] == 2
            types = unpack(await client.call_tool('list_object_types'))
            invoice = next(t for t in types['items'] if t['name'] == 'Invoice')
            rows = unpack(await client.call_tool('query_objects', {'type_id': invoice['id'], 'limit': 1}))
            assert len(rows['rows']) == 1 and rows['total'] == 5
            record_id = rows['rows'][0][invoice['primary_key']]
            linked = unpack(await client.call_tool('get_object_with_links', {'type_id': invoice['id'], 'record_id': record_id}))
            assert linked['links'][0]['rows'] and linked['object'][invoice['primary_key']] == record_id
            bad = await client.call_tool('preview_dataset_schema', {'dataset_id': other})
            assert bad.is_error
            datasets = unpack(await client.call_tool('list_datasets'))
            schema = unpack(await client.call_tool('preview_dataset_schema', {'dataset_id': datasets['items'][0]['id']}))
            assert schema['schema'] and 'rows' not in schema
            flow = next(f for f in seed['workflows'] if f['name'] == 'Overdue client totals')
            job = unpack(await client.call_tool('run_workflow', {'workflow_id': flow['id']}))
            assert job['status'] in ('queued', 'running', 'succeeded')
            for _ in range(100):
                status = unpack(await client.call_tool('get_run_status', {'run_id': job['run_id']}))
                if status['status'] not in ('queued', 'running'):
                    break
                await asyncio.sleep(.03)
            assert status['status'] == 'succeeded'
            assert status['trigger_source'] == 'mcp'
            action_resp = rest.post(f'/workspaces/{workspace}/ontology/actions', json={
                'name': 'Manual payment fixture', 'object_type_id': invoice['id'], 'kind': 'update',
                'config': {'allowed_properties': ['status']}, 'execution_mode': 'auto'})
            action_resp.raise_for_status()
            action = action_resp.json()
            draft = unpack(await client.call_tool('execute_action', {'action_id': action['id'], 'record_id': record_id,
                                                                     'parameters': {'status': 'paid'}}))
            assert draft['status'] == 'pending'
            current = rest.get(f'/workspaces/{workspace}/objects/{invoice["id"]}/{record_id}').json()
            assert current['status'] == rows['rows'][0]['status']
            pending = unpack(await client.call_tool('list_review_queue'))['items']
            assert [item['id'] for item in pending] == [draft['id']]
            saved = rest.post(f'/workspaces/{workspace}/workflows', json={
                'name': 'Auto save invoices', 'dataset_id': invoice['dataset_id'],
                'nodes': [{'id': 'write', 'type': 'write_ontology', 'label': 'Save', 'inputs': [],
                           'execution_mode': 'auto', 'config': {'object_type_id': invoice['id']}}]})
            saved.raise_for_status()
            auto_run = unpack(await client.call_tool('run_workflow', {'workflow_id': saved.json()['id']}))
            for _ in range(100):
                status = unpack(await client.call_tool('get_run_status', {'run_id': auto_run['run_id']}))
                if status['status'] not in ('queued', 'running'):
                    break
                await asyncio.sleep(.03)
            assert status['status'] == 'succeeded'
            pending = unpack(await client.call_tool('list_review_queue'))['items']
            assert any(item.get('run_id') == auto_run['run_id'] for item in pending)
        # A second workspace cannot use a discovered dataset ID from the first one.
        async with http_client(f'{address}/mcp?workspace={other}', token) as client:
            assert unpack(await client.call_tool('list_datasets'))['items'] == []
            assert (await client.call_tool('preview_dataset_schema', {'dataset_id': datasets['items'][0]['id']})).is_error

    asyncio.run(check())
    entries = [e for e in rest.get(f'/workspaces/{workspace}/audit').json() if e['operation'] == 'mcp_tool']
    assert {e['tool'] for e in entries} >= {'run_workflow', 'execute_action', 'query_objects'}
    assert {e['status'] for e in entries} == {'failed', 'completed'}
    assert all('parameters' not in e for e in entries)


def test_stdio_scope_and_legacy_handshake(engine):
    address, _, workspace, _, token = engine

    async def check():
        env = {'OPEN_KILN_TOKEN': token}
        server = StdioServerParameters(command=sys.executable, args=['-m', 'open_kiln.mcp_server', '--workspace',
            workspace, '--url', address + '/mcp'], env=env)
        async with Client(server, mode='legacy', read_timeout_seconds=20) as client:
            assert len((await client.list_tools()).tools) == 10
            assert unpack(await client.call_tool('list_datasets'))['total'] == 2
            resource = await client.read_resource('kiln://workspace/workflows')
            assert json.loads(resource.contents[0].text)['total'] == 2
        async with http_client(f'{address}/mcp?workspace={workspace}', token, mode='legacy') as legacy:
            assert unpack(await legacy.call_tool('list_datasets'))['total'] == 2

    asyncio.run(check())

def test_tenant_middleware_distinguishes_internal_dispatch_from_client_headers(tmp_path):
    from fastapi.testclient import TestClient
    from starlette.middleware.base import BaseHTTPMiddleware
    from starlette.responses import JSONResponse
    from open_kiln.mcp_server import mcp_workspace_context, workspace_id
    from open_kiln.storage import Store

    store = Store(tmp_path)
    for w in ('one', 'two'):
        store.put('workspace', {'id': w, 'name': w})
        store.put('dataset', {'id': w + '_dataset', 'name': w}, w)
    nested = []

    class TenantKeyMiddleware(BaseHTTPMiddleware):
        async def dispatch(self, request, call_next):
            scope = mcp_workspace_context.get()
            path = request.url.path
            if request.headers.get('x-api-key') != 'key-for-one':
                return JSONResponse({}, status_code=401)
            if path == '/mcp' and scope is None and workspace_id(request) == 'one':
                return await call_next(request)
            if scope == 'one' and path == '/api/v1/workspaces/one/datasets':
                nested.append(scope)
                return await call_next(request)
            return JSONResponse({}, status_code=403)

    app = create_app(store=store, auth_middleware=TenantKeyMiddleware)
    headers = {'X-API-Key': 'key-for-one', 'Accept': 'application/json, text/event-stream',
               'MCP-Protocol-Version': '2025-11-25'}
    message = {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
               'params': {'name': 'list_datasets', 'arguments': {}}}
    with TestClient(app, base_url='http://127.0.0.1') as client:
        response = client.post('/mcp?workspace=one', headers=headers, json=message)
        assert response.status_code == 200, response.text
        value = json.loads(response.json()['result']['content'][0]['text'])
        assert value['items'] == [{'id': 'one_dataset', 'name': 'one'}] and nested == ['one']
        assert client.post('/mcp?workspace=two', headers=headers, json=message).status_code == 403
        spoof = {**headers, 'X-Open-Kiln-Workspace': 'one', 'X-MCP-Workspace-Context': 'one'}
        assert client.get('/api/v1/workspaces/one/datasets', headers=spoof).status_code == 403
        assert client.post('/mcp?workspace=one', json=message).status_code == 401
    assert mcp_workspace_context.get() is None
