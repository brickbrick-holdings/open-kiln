import sqlite3
import time
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from fastapi.testclient import TestClient

from open_kiln.app import create_app


def post(client, path, data):
    response = client.post(path, json=data)
    assert response.is_success, response.text
    return response.json()


def workspace(client):
    return '/api/v1/workspaces/' + post(client, '/api/v1/workspaces', {'name': 'Ops'})['id']


def watch(client, base, dataset, *, nodes=None, triggers=None):
    triggers = triggers if triggers is not None else [{'type': 'on_ingest', 'dataset_id': dataset}]
    return post(client, base + '/workflows', {
        'name': 'Monitor', 'dataset_id': dataset, 'nodes': nodes or [], 'triggers': triggers})


def settled(client, base, count):
    until = time.monotonic() + 12
    items = []
    while time.monotonic() < until:
        items = client.get(base + '/runs').json()
        if len(items) >= count and all(r['status'] not in ('running', 'queued') for r in items):
            assert all(r['status'] == 'succeeded' for r in items), items
            return items
        time.sleep(.03)
    raise AssertionError(items)


def test_background_file_connector_and_webhook_revisions(tmp_path, monkeypatch):
    monkeypatch.setenv('TEST_SECRET', 'fixture')
    monkeypatch.setenv('OPEN_KILN_ALLOWED_PATHS', str(tmp_path))
    with TestClient(create_app(tmp_path / 'store')) as c:
        base = workspace(c)
        data = post(c, base + '/ingest/rows', {'name': 'Upload', 'rows': [{'x': 0}]})
        flow = watch(c, base, data['id'])
        revisions = []
        for value in (1, 2):
            r = c.post(base + '/ingest/file', files={'file': ('sample.csv', f'x\n{value}\n')},
                       data={'dataset_id': data['id'], 'mode': 'replace'})
            assert r.status_code == 200, r.text
            revisions.append(r.json()['revision_id'])
        items = settled(c, base, 2)
        assert all(r['trigger_source'] == 'on_ingest' and r['workflow_id'] == flow['id'] for r in items)
        assert sorted(r['input_revision_id'] for r in items) == sorted(revisions)
        manual = post(c, base + '/workflows/' + flow['id'] + '/run?sync=true', {})
        assert manual['trigger_source'] == 'manual'

        hook = post(c, base + '/sources', {'kind': 'webhook', 'name': 'Feed', 'config': {'secret_env': 'TEST_SECRET'}})
        url = base + '/sources/' + hook['id'] + '/webhook'
        initial = c.post(url, headers={'X-Webhook-Secret': 'fixture'}, json=[{'x': 1}]).json()
        watch(c, base, initial['id'])
        updated = c.post(url, headers={'X-Webhook-Secret': 'fixture'}, json=[{'x': 2}]).json()
        assert updated['revision_id'] in [r['input_revision_id'] for r in settled(c, base, 4)]

        source_file = tmp_path / 'data.sqlite'
        with sqlite3.connect(source_file) as conn:
            conn.execute('CREATE TABLE invoices (id INTEGER)')
            conn.execute('INSERT INTO invoices VALUES (1)')
        source = post(c, base + '/sources', {'kind': 'sqlite', 'name': 'Invoices',
                                             'config': {'path': str(source_file), 'table': 'invoices'}})
        sync = base + '/sources/' + source['id'] + '/sync?sync=true'
        initial = post(c, sync, {})
        watch(c, base, initial['id'])
        updated = post(c, sync, {})
        assert updated['revision_id'] in [r['input_revision_id'] for r in settled(c, base, 5)]


def test_restart_retry_deduplication_and_causal_cycle(tmp_path):
    app = create_app(tmp_path)
    app.state.scheduler.start = lambda: None  # Simulate a paused scheduler while uploads still commit.
    with TestClient(app) as c:
        base = workspace(c)
        w = base.rsplit('/', 1)[-1]
        a = post(c, base + '/ingest/rows', {'name': 'A', 'rows': [{'v': 0}]})
        b = post(c, base + '/ingest/rows', {'name': 'B', 'rows': [{'v': 0}]})
        def write(name):
            return [{'id': 'write', 'label': 'Write', 'type': 'write_dataset', 'inputs': [],
                     'config': {'dataset_name': name}}]
        ab = watch(c, base, a['id'], nodes=write('B'))
        ba = watch(c, base, b['id'], nodes=write('A'))
        post(c, base + '/ingest/rows', {'name': 'A', 'dataset_id': a['id'], 'rows': [{'v': 2}]})
        event, = app.state.store.list('trigger_event', w)
        original = app.state.scheduler.submit
        def busy(*args):
            raise HTTPException(429, 'Fixture queue is full')
        app.state.scheduler.submit = busy
        app.state.scheduler.tick()
        pending, = app.state.store.list('trigger_event', w)
        assert pending['attempts'] == 1 and pending['id'] == event['id']
        app.state.scheduler.submit = original
        assert c.get(base + '/runs').json() == []
    app = create_app(tmp_path)
    app.state.scheduler.start = lambda: None
    with TestClient(app) as c:
        after_retry = datetime.now(timezone.utc) + timedelta(minutes=1)
        app.state.scheduler.tick(after_retry)
        first, = settled(c, base, 1)
        assert first['id'] == event['id'] and first['workflow_id'] == ab['id']
        # Simulate a crash between durable admission and deleting its outbox row.
        app.state.store.put('trigger_event', event, w)
        app.state.scheduler.tick(after_retry)
        items = settled(c, base, 2)
        assert {r['workflow_id'] for r in items} == {ab['id'], ba['id']}
        app.state.scheduler.tick(after_retry)
        assert app.state.store.list('trigger_event', w) == []
        assert len(c.get(base + '/runs').json()) == 2


def test_cron_distributed_hook_and_trigger_validation(tmp_path):
    class Leader:
        enabled = False
        def visit_workspaces(self, callback):
            if self.enabled:
                callback(self.workspace)
    leader = Leader()
    app = create_app(tmp_path, scheduler_backend=leader)
    app.state.scheduler.start = lambda: None
    with TestClient(app) as c:
        base = workspace(c)
        leader.workspace = base.rsplit('/', 1)[-1]
        data = post(c, base + '/ingest/rows', {'name': 'Input', 'rows': []})
        flow = watch(c, base, data['id'], triggers=[{'type': 'cron', 'schedule': 'daily', 'timezone': 'America/Chicago'}])
        noon = datetime(datetime.now().year + 1, 1, 2, 12, tzinfo=timezone.utc)
        midnight = noon - timedelta(hours=6)
        app.state.scheduler.tick(midnight)
        assert c.get(base + '/runs').json() == []
        leader.enabled = True
        app.state.scheduler.tick(noon)
        assert c.get(base + '/runs').json() == []
        for _ in range(2):
            app.state.scheduler.tick(midnight)
        only, = settled(c, base, 1)
        assert only['trigger_source'] == 'cron' and only['workflow_id'] == flow['id']
        assert only['trigger_context']['scheduled_at'] == midnight.isoformat()
        clean = {'name': 'Invalid', 'dataset_id': data['id'], 'nodes': []}
        for triggers in ([{'type': 'on_ingest', 'dataset_id': 'foreign'}], [{'type': 'cron', 'schedule': 'invalid'}],
                         [{'type': 'cron', 'schedule': 'daily', 'timezone': 'Bogus/Zone'}], flow['triggers'] * 2):
            assert c.post(base + '/workflows', json={**clean, 'triggers': triggers}).status_code == 422


def test_draft_only_propagates_to_event_driven_workflow(tmp_path):
    with TestClient(create_app(tmp_path)) as c:
        base = workspace(c)
        raw = post(c, base + '/ingest/rows', {'name': 'Raw', 'rows': [{'id': 2}]})
        intermediate = post(c, base + '/ingest/rows', {'name': 'Silver', 'rows': [{'id': 1}]})
        ledger = post(c, base + '/ingest/rows', {'name': 'Ledger', 'rows': [{'id': 1}]})
        obj = post(c, base + '/ontology/types', {'name': 'Bill', 'dataset_id': ledger['id'], 'primary_key': 'id',
                   'properties': [{'name': 'id', 'source_column': 'id', 'type': 'integer', 'required': True}]})
        watch(c, base, intermediate['id'], nodes=[
            {'id': 'write', 'label': 'Write', 'type': 'write_ontology', 'execution_mode': 'auto',
             'inputs': [], 'config': {'object_type_id': obj['id']}}])
        parent = watch(c, base, raw['id'], triggers=[], nodes=[
            {'id': 'save', 'label': 'Save', 'type': 'write_dataset', 'inputs': [], 'config': {'dataset_name': 'Silver'}}])
        post(c, base + '/workflows/' + parent['id'] + '/run?draft_only=true&sync=true', {})
        assert {r['trigger_source'] for r in settled(c, base, 2)} == {'manual', 'on_ingest'}
        assert c.get(base + '/datasets/' + ledger['id']).json()['dataset']['revision_id'] == ledger['revision_id']
        assert c.get(base + '/reviews').json()[0]['status'] == 'pending'
