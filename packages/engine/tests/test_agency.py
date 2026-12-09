from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
from fastapi.testclient import TestClient
from open_kiln.app import create_app


def new_sample(client):
    w = client.post('/api/v1/workspaces', json={'name': 'Agency'}).json()['id']
    base = '/api/v1/workspaces/' + w
    response = client.post(base + '/seed')
    assert response.status_code == 200, response.text
    return w, base, response.json()


def test_review_is_scoped_stale_safe_and_claimed_once(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        _, base, _ = new_sample(client)
        action = next(a for a in client.get(base + '/ontology').json()['actions'] if a['name'] == 'Mark invoice paid')
        url = base + '/actions/' + action['id'] + '/execute'
        body = {'record_id': 'invoice-001', 'parameters': {'status': 'paid'}}
        draft = client.post(url, json=body).json()
        assert draft['status'] == 'pending'
        assert not any(key.startswith('_') for key in draft)
        ident = draft['id']
        assert client.post('/api/v1/workspaces/other/reviews/' + ident + '/approve').status_code == 404
        assert client.post(base + '/reviews/' + ident + '/reject').json()['status'] == 'rejected'
        assert client.post(base + '/reviews/' + ident + '/approve').status_code == 409
        first, second = [client.post(url, json=body).json()['id'] for _ in range(2)]
        with ThreadPoolExecutor(2) as pool:
            responses = list(pool.map(lambda _: client.post(base + '/reviews/' + first + '/approve'), range(2)))
        assert sorted(r.status_code for r in responses) == [200, 409]
        stale = client.post(base + '/reviews/' + second + '/approve')
        assert stale.status_code == 400 and 'changed' in stale.text
        assert len([a for a in client.get(base + '/audit').json() if a['operation'] == 'action_execute']) == 1


def test_monthly_receipt_uses_pinned_rates_excludes_replays_and_exports(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        _, base, seed = new_sample(client)
        flow = seed['workflows'][0]
        update = {k: flow[k] for k in ('dataset_id', 'name', 'nodes')}
        update['roi'] = {'minutes_per_record': 6, 'labor_hourly_usd': 40}
        flow_url = base + '/workflows/' + flow['id']
        assert client.put(flow_url, json=update).status_code == 200
        run = client.post(flow_url + '/run?sync=true').json()
        replay = client.post(base + '/runs/' + run['id'] + '/replay?sync=true', json={})
        assert replay.status_code == 200, replay.text
        month = datetime.now(timezone.utc).strftime('%Y-%m')
        receipt = client.get(base + '/roi-summary?month=' + month).json()
        assert (receipt['runs'], receipt['records_processed'], receipt['minutes_saved'], receipt['labor_dollars_saved']) == (1, 5, 30, 20)
        assert client.get(base + '/roi-summary?month=2000-01').json()['runs'] == 0
        assert client.get(base + '/roi-summary?month=2026-13').status_code == 400
        assert 'Estimated minutes saved | 30' in client.get(base + '/roi-summary?format=markdown').text
        assert 'minutes_saved,labor_dollars_saved' in client.get(base + '/roi-summary?format=csv').text


def test_template_restores_empty_data_and_remapped_definitions(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        _, base, seed = new_sample(client)
        typ = seed['object_types'][0]
        action = client.post(base + '/ontology/actions', json={
            'name': 'Outbound', 'kind': 'update', 'object_type_id': typ['id'],
            'config': {'allowed_properties': [], 'access_token': 'secret-not-for-export'}})
        assert action.status_code == 200, action.text
        template = client.get(base + '/template').json()
        serialized = json.dumps(template)
        seeded_prompt = seed['workflows'][1]['nodes'][0]['config']['prompt']
        for private in ('secret-not-for-export', 'invoice-001', seed['datasets'][0]['id'], seeded_prompt):
            assert private not in serialized
        response = client.post('/api/v1/workspaces/from-template', json={'name': 'Clone', 'template': template})
        assert response.status_code == 200, response.text
        other = '/api/v1/workspaces/' + response.json()['id']
        datasets = client.get(other + '/datasets').json()
        assert len(datasets) == 2 and all(t['row_count'] == 0 and t['schema'] for t in datasets)
        ontology = client.get(other + '/ontology').json()
        assert len(ontology['object_types']) == 2 and len(ontology['link_types']) == 1
        assert {t['dataset_id'] for t in ontology['object_types']} == {d['id'] for d in datasets}
        assert len(client.get(other + '/workflows').json()) == 2 and len(client.get(other + '/views').json()) == 2
        assert client.get(other + '/roi-summary').json()['records_processed'] == 0
        template['workflows'][0]['dataset_id'] = seed['datasets'][0]['id']
        invalid = client.post('/api/v1/workspaces/from-template', json={'name': 'Invalid', 'template': template})
        assert invalid.status_code == 400 and len(client.get('/api/v1/workspaces').json()) == 2
