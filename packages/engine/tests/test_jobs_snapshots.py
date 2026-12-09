"""Exercise queued execution through HTTP and inspect the actual stored receipts."""
import threading
import time

from fastapi.testclient import TestClient

from open_kiln.app import create_app
from open_kiln.workflows import Workflows


def wait_terminal(client, path):
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        response = client.get(path)
        assert response.status_code == 200, response.text
        record = response.json()
        if record['status'] not in ('queued', 'running'):
            return record
        time.sleep(.025)
    raise AssertionError(f'Job at {path} did not finish')


def make_workflow(client):
    w = client.post('/api/v1/workspaces', json={'name':'Warehouse'}).json()['id']
    base = f'/api/v1/workspaces/{w}'
    data = client.post(base + '/ingest/rows', json={'name':'Batches', 'rows':[{'id':i} for i in range(20)]}).json()
    spec = {'name':'Middle rows', 'dataset_id':data['id'], 'nodes':[
        {'id':'filter', 'type':'filter', 'label':'Positive', 'inputs':[], 'config':{'column':'id','operator':'gt','value':1}},
        {'id':'bound', 'type':'filter', 'label':'Under ten', 'inputs':['filter'], 'config':{'column':'id','operator':'lt','value':10}}
    ]}
    flow = client.post(base + '/workflows', json=spec)
    assert flow.status_code == 200, flow.text
    return w, base, flow.json()['id']


def test_paginated_snapshots_and_replay_persist_without_inline_arrays(tmp_path):
    app = create_app(tmp_path)
    with TestClient(app) as client:
        w, base, flow = make_workflow(client)
        queued = client.post(f'{base}/workflows/{flow}/run')
        assert queued.status_code == 202 and queued.json()['status'] == 'queued'
        ident = queued.json()['run_id']
        path = base + '/runs/' + ident
        detail = wait_terminal(client, path)
        assert detail['status'] == 'succeeded', detail
        assert len(detail['steps'][0]['output']) == 5
        record = app.state.store.get('run', ident, w)
        assert all('input' not in s and 'output' not in s and 'output_revision_id' in s for s in record['steps'])
        result = client.get(path + '/steps/filter', params={'side':'output','offset':14,'limit':3}).json()
        assert result['total'] == 18 and [row['id'] for row in result['rows']] == [16,17,18]
        diff = client.get(path + '/steps/filter', params={'side':'diff','offset':1,'limit':1}).json()
        assert diff['total'] == 2 and diff['rows'][0]['change'] == 'input_only' and diff['rows'][0]['row']['id'] == 1
        assert client.get(path + '/steps/filter?limit=0').status_code == 400
        foreign = client.post('/api/v1/workspaces', json={'name':'Other'}).json()['id']
        assert client.get(f'/api/v1/workspaces/{foreign}/runs/{ident}/steps/filter').status_code == 404
        replay = client.post(path + '/replay', json={})
        assert replay.status_code == 202
        replayed = wait_terminal(client, base + '/runs/' + replay.json()['run_id'])
        assert replayed['status'] == 'succeeded' and replayed['input_revision_id'] == detail['input_revision_id']

    with TestClient(create_app(tmp_path)) as reopened:
        assert reopened.get(path + '/steps/filter?side=input&offset=19').json()['rows'][0]['id'] == 19


def test_operator_can_cancel_an_active_run_between_steps(tmp_path, monkeypatch):
    entered, release = threading.Event(), threading.Event()
    original = Workflows.execute_node

    def pause_first(workflows, w, node, *args, **kwargs):
        if node['id'] == 'filter':
            entered.set()
            assert release.wait(10), 'Test never released the first step'
        return original(workflows, w, node, *args, **kwargs)

    monkeypatch.setattr(Workflows, 'execute_node', pause_first)
    with TestClient(create_app(tmp_path)) as client:
        w, base, flow = make_workflow(client)
        ident = client.post(f'{base}/workflows/{flow}/run').json()['run_id']
        path = base + '/runs/' + ident
        try:
            assert entered.wait(5)
            assert client.get(path).json()['status'] == 'running'
            assert client.post(path + '/cancel').status_code == 200
        finally:
            release.set()
        assert wait_terminal(client, path)['status'] == 'cancelled'


def test_source_job_records_failure_and_restart_interrupts_abandoned_jobs(tmp_path):
    app = create_app(tmp_path)
    with TestClient(app) as client:
        w, base, _ = make_workflow(client)
        src = client.post(base + '/sources', json={'name':'Incoming','kind':'webhook','config':{'secret_env':'WEBHOOK_KEY'}}).json()
        response = client.post(base + '/sources/' + src['id'] + '/sync')
        assert response.status_code == 202
        result = wait_terminal(client, base + '/jobs/' + response.json()['job_id'])
        assert result['status'] == 'failed' and 'webhook' in result['error']
        app.state.store.put('job', {'id':'abandoned', 'status':'running'}, w)
        app.state.store.put('run', {'id':'legacy', 'workspace_id':w, 'status':'completed',
              'steps':[{'node_id':'old', 'input':[{'id':1}], 'output':[{'id':2}]}]}, w)
    with TestClient(create_app(tmp_path)) as reopened:
        assert reopened.get(base + '/jobs/abandoned').json()['status'] == 'failed'
        assert reopened.get(base + '/runs/legacy/steps/old?side=output').json()['rows'] == [{'id':2}]
