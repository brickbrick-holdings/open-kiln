import pytest
from fastapi.testclient import TestClient
from open_kiln.app import create_app


@pytest.fixture
def api(tmp_path):
    app = create_app(tmp_path)
    with TestClient(app) as client:
        def post(path, body):
            response = client.post('/api/v1' + path, json=body)
            assert response.status_code == 200, response.text
            return response.json()
        w = post('/workspaces', {'name': 'Planning'})['id']
        yield app.state.store, w, lambda path, body: post(f'/workspaces/{w}' + path, body)


def node(ident, kind, cfg, *parents, mode='auto'):
    return {'id': ident, 'type': kind, 'label': ident, 'config': cfg, 'inputs': list(parents), 'execution_mode': mode}


def inventory(store, w):
    return {kind: store.list(kind, w) for kind in ('dataset', 'revision', 'workflow_materialization',
            'run', 'review', 'audit', 'trigger_event')}


@pytest.mark.parametrize(('mode', 'delta'), [('replace', (1, 1, 1, 1)), ('upsert', (1, 1, 0, 2))])
def test_keyed_target_and_quarantine_match_committed_revision(api, mode, delta):
    store, w, post = api
    raw = post('/ingest/rows', {'name': 'Bronze', 'rows': [
        {'sku': 'a', 'qty': 2}, {'sku': 'b', 'qty': 3}, {'sku': 'b', 'qty': 5}, {'sku': 'n', 'qty': 1}]})
    old = post('/ingest/rows', {'name': 'Silver', 'primary_key': 'sku', 'rows': [
        {'sku': 'a', 'qty': 1}, {'sku': 'b', 'qty': 3}, {'sku': 'z', 'qty': 5}]})
    spec = {'name': 'Silver preview', 'dataset_id': raw['id'], 'nodes': [
        node('clean', 'deduplicate', {'key_columns': ['sku'], 'quarantine_dataset_name': 'Rejected'}),
        node('save', 'write_dataset', {'dataset_name': 'Silver', 'mode': mode}, 'clean')]}
    original = inventory(store, w)
    preview = post('/workflows/preview', spec)['impact']
    assert inventory(store, w) == original
    assert preview['status'] == 'exact' and preview['failed'] == 0 and preview['quarantined'] == 1
    assert tuple(preview[k] for k in ('added', 'modified', 'removed', 'unchanged')) == delta
    quarantine, target = preview['targets']
    assert quarantine['kind'] == 'quarantine' and quarantine['added'] == 1
    assert target['base_revision_id'] == old['revision_id'] and target['comparison'] == 'primary_key'
    flow = post('/workflows', spec)
    assert post(f"/workflows/{flow['id']}/run?sync=true", {})['status'] == 'completed'
    updated = store.get('dataset', old['id'], w)
    assert target['after_rows'] == updated['row_count'] and target['schema_diff'] == updated['schema_diff']


def test_keyless_replace_append_and_schema_changes(api):
    store, w, post = api
    raw = post('/ingest/rows', {'name': 'Incoming', 'rows': [{'state': 'yes'}, {'state': 'yes'}]})
    post('/ingest/rows', {'name': 'Legacy', 'rows': [{'old': 1}]})
    spec = {'name': 'Materialize twice', 'dataset_id': raw['id'], 'nodes': [
        node('replace', 'write_dataset', {'dataset_name': 'Legacy', 'mode': 'replace'}),
        node('append', 'write_dataset', {'dataset_name': 'Legacy', 'mode': 'append'}, 'replace')]}
    initial = inventory(store, w)
    preview = post('/workflows/preview', spec)['impact']
    assert inventory(store, w) == initial
    first, second = preview['targets']
    assert (first['comparison'], first['added'], first['removed']) == ('row_multiset', 2, 1)
    assert [v['name'] for v in first['schema_diff']['removed']] == ['old']
    assert [v['name'] for v in first['schema_diff']['added']] == ['state']
    assert (second['before_rows'], second['after_rows'], second['added'], second['unchanged']) == (2, 4, 2, 2)
    assert second['base_node_id'] == 'replace' and second['base_revision_id'] is None


def test_ontology_draft_casts_identity_and_atomic_failure(api):
    store, w, post = api
    old = post('/ingest/rows', {'name': 'Prices', 'rows': [
        {'raw_id': '007', 'value': 2, 'memo': 'keep'}, {'raw_id': '008', 'value': 9, 'memo': 'keep'}]})
    obj = post('/ontology/types', {'name': 'Price', 'dataset_id': old['id'], 'primary_key': 'sku',
        'properties': [{'name': 'sku', 'source_column': 'raw_id', 'required': True, 'type': 'integer'},
                       {'name': 'amount', 'source_column': 'value', 'type': 'integer', 'required': True}]})
    source = post('/ingest/rows', {'name': 'Changes', 'rows': [{'sku': 7, 'amount': '12'}, {'sku': 9, 'amount': '5'}]})
    spec = {'name': 'Update price', 'dataset_id': source['id'], 'nodes': [
        node('propose', 'write_ontology', {'object_type_id': obj['id']}, mode='draft_review')]}
    original = inventory(store, w)
    impact = post('/workflows/preview', spec)['impact']
    assert inventory(store, w) == original
    assert (impact['added'], impact['modified'], impact['unchanged']) == (1, 1, 1)
    assert impact['targets'][0]['requires_review'] and impact['targets'][0]['name'] == 'Price'
    flow = post('/workflows', spec)
    assert post(f"/workflows/{flow['id']}/run?sync=true", {})['status'] == 'completed'
    assert store.get('dataset', old['id'], w)['revision_id'] == old['revision_id']
    review = store.list('review', w)[0]
    post(f"/reviews/{review['id']}/approve", {})
    actual = store.get('dataset', old['id'], w)
    assert actual['row_count'] == impact['targets'][0]['after_rows']
    assert actual['schema_diff'] == impact['targets'][0]['schema_diff']
    assert store.rows(actual['revision_id'])[0]['raw_id'] == '007'
    invalid = post('/ingest/rows', {'name': 'Invalid', 'rows': [{'sku': 7, 'amount': 'ok'}, {'sku': 1, 'amount': '2'}]})
    spec['dataset_id'] = invalid['id']
    original = inventory(store, w)
    impact = post('/workflows/preview', spec)['impact']
    assert inventory(store, w) == original
    assert (impact['failed'], impact['added'], impact['modified']) == (2, 0, 0)
    assert impact['targets'][0]['status'] == 'failed' and 'cast' in impact['issues'][0]['reason']


def test_link_constraint_blocks_entire_dataset_write(api):
    store, w, post = api
    def typed(label, row):
        data = post('/ingest/rows', {'name': label, 'rows': [row]})
        typ = post('/ontology/types', {'name': label, 'dataset_id': data['id'], 'primary_key': 'id',
            'properties': [{'name': k, 'source_column': k, 'type': 'string'} for k in row]})
        return data, typ
    target, parent = typed('Organizations', {'id': '1', 'legal_name': 'Acme'})
    _, child = typed('Reports', {'id': 'R', 'business': 'Acme'})
    post('/ontology/links', {'name': 'Reports by organization', 'source_type_id': parent['id'],
        'source_property': 'legal_name', 'target_type_id': child['id'], 'target_property': 'business',
        'cardinality': '1:N', 'match': 'exact'})
    raw = post('/ingest/rows', {'name': 'Incoming', 'rows': [{'id': '2', 'legal_name': 'Acme'}]})
    spec = {'name': 'Append', 'dataset_id': raw['id'], 'nodes': [
        node('save', 'write_dataset', {'dataset_name': target['name'], 'mode': 'append'})]}
    initial = inventory(store, w)
    impact = post('/workflows/preview', spec)['impact']
    assert inventory(store, w) == initial
    assert impact['status'] == 'exact' and impact['failed'] == 1 and impact['added'] == 0
    assert impact['targets'][0]['before_rows'] == impact['targets'][0]['after_rows'] == 1
    assert 'cardinality' in impact['targets'][0]['reason']
    flow = post('/workflows', spec)
    run = post(f"/workflows/{flow['id']}/run?sync=true", {})
    assert run['status'] == 'failed' and 'cardinality' in run['error']


def test_external_steps_and_dependent_impacts_are_unavailable(api, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail('Preview performed external execution or DNS validation')
    monkeypatch.setattr('open_kiln.workflows.check_url', forbidden)
    monkeypatch.setattr('open_kiln.workflows.request_json', forbidden)
    monkeypatch.setattr('open_kiln.ai.AI.generate', forbidden)
    store, w, post = api
    raw = post('/ingest/rows', {'name': 'Source', 'rows': [{'x': 'hello'}]})
    prior = node('valid', 'write_dataset', {'dataset_name': 'Known'})
    sink = node('unknown', 'write_dataset', {'dataset_name': 'Unknown'}, 'external')
    for external in [node('external', 'http', {'method': 'GET', 'url': 'https://example.org', 'output_column': 'y'}),
                     node('external', 'ai_classify', {'source_column': 'x', 'prompt': 'Label', 'labels': ['OK'], 'threshold': .8})]:
        before = inventory(store, w)
        impact = post('/workflows/preview', {'name': 'Preview', 'dataset_id': raw['id'], 'nodes': [prior, external, sink]})['impact']
        assert inventory(store, w) == before
        assert impact['status'] == 'partial' and impact['added'] == 1
        assert impact['targets'][1]['status'] == 'unavailable' and impact['targets'][1]['after_rows'] is None
        assert impact['issues'][0]['node_id'] == 'external'
        only = post('/workflows/preview', {'name': 'Preview', 'dataset_id': raw['id'], 'nodes': [external, sink]})
        assert only['impact']['status'] == 'unavailable'
