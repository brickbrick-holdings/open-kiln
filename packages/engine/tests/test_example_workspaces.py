"""Load the distributed example files and exercise the operator paths via HTTP."""
import json
import runpy
from pathlib import Path

from fastapi.testclient import TestClient
from open_kiln.app import create_app


LOADER = Path(__file__).resolve().parents[3] / 'examples' / 'load.py'
load_example = runpy.run_path(str(LOADER))['load_example']


def test_agency_and_supply_chain_examples(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        agency = load_example(client, 'agency-ops-seed')
        base = '/api/v1/workspaces/' + agency['id']
        flow = next(f for f in client.get(base + '/workflows').json() if f['name'] == 'Overdue client totals')
        run = client.post(base + '/workflows/' + flow['id'] + '/run?sync=true').json()
        assert run['status'] == 'completed'
        assert sorted(row['balance'] for row in run['steps'][-1]['output']) == [650, 2400, 3700]

        supply = load_example(client, 'supply-chain-bronze-silver')
        base = '/api/v1/workspaces/' + supply['id']
        datasets = {d['name']: d for d in client.get(base + '/datasets').json()}
        assert {n: d['row_count'] for n, d in datasets.items()} == {
            'Suppliers - Bronze': 154, 'Suppliers - Silver': 150, 'Suppliers - Quarantine': 4, 'Factories': 4,
        }
        current_run, = client.get(base + '/runs').json()
        rejected = client.get(base + '/datasets/' + datasets['Suppliers - Quarantine']['id']).json()['rows']
        assert sorted(r['_quarantine_reason'] for r in rejected) == ['duplicate_key'] * 3 + ['null_key']
        assert {r['supplier_id'] for r in rejected} == {'SUP-01', 'SUP-02', 'SUP-04', None}
        clean = client.get(base + '/datasets/' + datasets['Suppliers - Silver']['id'], params={'limit': 150}).json()['rows']
        assert len({row['supplier_id'] for row in clean}) == 150
        assert all(r['_lineage'][-1]['run_id'] == current_run['id'] for r in rejected)
        supplier = next(t for t in client.get(base + '/ontology').json()['object_types'] if t['name'] == 'Supplier')
        assert supplier['dataset_id'] == datasets['Suppliers - Silver']['id']
        obj = base + '/objects/' + supplier['id'] + '/SUP-01'
        assert client.get(obj).json()['supplier_name'] == 'Cinder Works Cooperative'
        assert {r['factory_name'] for r in client.get(obj + '/links').json()[0]['rows']} == {'North Kiln', 'Canal Press'}


def test_reconciliation_and_human_review(tmp_path, monkeypatch):
    seen = []

    def completion(url, method, body, headers, **kwargs):
        row = json.loads(body['messages'][-1]['content'].split('Input JSON:\n', 1)[1])['row']
        seen.append(row['invoice_id'])
        # Force the deterministic gates to catch even confidently misclassified discrepancies.
        classification = 'possible_duplicate' if 'duplicate' in row['vendor_note'] else 'clear'
        data = {'classification': classification, 'confidence': .99}
        return json.dumps({'choices': [{'message': {'content': json.dumps(data)}}]}).encode(), 'application/json'

    monkeypatch.setattr('open_kiln.ai.request_json', completion)
    with TestClient(create_app(tmp_path)) as client:
        w = load_example(client, 'invoice-po-reconciliation')
        base = '/api/v1/workspaces/' + w['id']
        assert seen == []
        views = {v['name']: base + '/views/' + v['id'] + '/rows' for v in client.get(base + '/views').json()}
        matches = {r['invoice_id']: r['match_status'] for r in client.get(views['Purchase order matches']).json()['rows']}
        assert matches == {'INV-101': 'matched', 'INV-102': 'amount_mismatch', 'INV-103': 'missing_po',
                           'INV-104': 'matched', 'INV-105': 'vendor_mismatch'}
        flow = next(f for f in client.get(base + '/workflows').json() if f['nodes'][0]['type'] == 'ai_classify')
        run = client.post(base + '/workflows/' + flow['id'] + '/run?sync=true').json()
        assert run['status'] == 'completed', run
        assert sorted(seen) == sorted(matches)
        queue = views['Invoice exceptions']
        assert client.get(queue).json()['total'] == 0
        draft, = client.get(base + '/reviews').json()
        assert draft['record_count'] == 5
        assert client.post(base + '/reviews/' + draft['id'] + '/approve').json()['status'] == 'approved'
        rows = client.get(queue).json()['rows']
        assert {row['invoice_id'] for row in rows} == {'INV-102', 'INV-103', 'INV-104', 'INV-105'}
        action, = client.get(base + '/ontology').json()['actions']
        resolution = client.post(base + '/actions/' + action['id'] + '/execute',
                                 json={'record_id': 'INV-104', 'parameters': {'needs_review': False}}).json()
        assert client.post(base + '/reviews/' + resolution['id'] + '/approve').json()['status'] == 'approved'
        assert client.get(queue).json()['total'] == 3
