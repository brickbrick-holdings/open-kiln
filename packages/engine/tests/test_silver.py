"""Bronze-to-Silver workflows through the public HTTP interface."""
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from open_kiln.app import create_app
from open_kiln.config import Deduplicate, WriteDataset
from open_kiln.silver import deduplicate_rows


@pytest.mark.parametrize(('keep', 'labels'), [
    ('first', ['old', 'other']),
    ('last', ['other', 'later-in-file']),
    ('latest_by_column', ['new', 'other']),
])
def test_key_selection_quarantine_and_stable_order(keep, labels):
    rows = [
        {'group': 'A', 'id': 0, 't': '2026-04-01T10:00:00+03:00', 'v': 'old'},
        {'group': 'A', 'id': 0, 't': '2026-04-01T08:30:00Z', 'v': 'new'},
        {'group': 'B', 'id': 0, 't': None, 'v': 'other'},
        {'group': 'A', 'id': 0, 't': '2026-04-01T08:30:00Z', 'v': 'later-in-file'},
        {'group': ' ', 'id': 0, 'v': 'blank'},
        {'group': 'C', 'v': 'missing'},
        {'group': 'D', 'id': {}, 'v': 'nonscalar'},
    ]
    kept, quarantine = deduplicate_rows(rows, {'key_columns': ['group', 'id'], 'keep': keep, 'latest_by_column': 't'})
    assert [r['v'] for r in kept] == labels
    assert [r['_quarantine_reason'] for r in quarantine[-3:]] == ['null_key', 'null_key', 'invalid_key']
    assert len([r for r in quarantine if r['_quarantine_reason'] == 'duplicate_key']) == 2
    assert not any('_quarantine_reason' in row for row in rows)


def test_config_and_reason_collisions():
    assert WriteDataset(name='Silver').dataset_name == 'Silver'
    assert Deduplicate(key_columns=['id'], keep='latest_by_column', order_column='t').latest_by_column == 't'
    for invalid in ({'key_columns': []}, {'key_columns': ['id', 'id']}, {'key_columns': ['_lineage']},
                    {'key_columns': ['id'], 'keep': 'latest_by_column'}):
        with pytest.raises(ValidationError):
            Deduplicate.model_validate(invalid)
    rows = [{'id': None, '_quarantine_reason': 'unmodified'}]
    _, rejected = deduplicate_rows(rows, {'key_columns': ['id']})
    assert rejected == [{**rows[0], '_quarantine_reason_': 'null_key'}]


def test_silver_workflow_lineage_preview_replay_and_tenant_scope(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        def workspace(name):
            workspace_id = client.post('/api/v1/workspaces', json={'name': name}).json()['id']
            return f'/api/v1/workspaces/{workspace_id}'
        base, other = workspace('Agency'), workspace('Other')
        foreign = client.post(other + '/ingest/rows', json={'name': 'Silver', 'rows': [{'id': 99}]}).json()
        raw_rows = [{'id': 1, 'n': 1}, {'id': '1', 'n': 3}, {'id': None, 'n': 5}, {'id': 2, 'n': 2}]
        bronze = client.post(base + '/ingest/rows', json={'name': 'Bronze', 'rows': raw_rows}).json()
        nodes = [
            {'id': 'clean', 'label': 'Clean', 'type': 'deduplicate', 'inputs': [],
             'config': {'key_columns': ['id'], 'keep': 'latest_by_column', 'latest_by_column': 'n',
                        'quarantine_dataset_name': 'Rejected'}},
            {'id': 'save', 'label': 'Silver', 'type': 'write_dataset', 'inputs': ['clean'],
             'config': {'dataset_name': 'Silver', 'mode': 'upsert', 'primary_key': 'id'}},
        ]
        spec = {'name': 'Clean IDs', 'dataset_id': bronze['id'], 'nodes': nodes}
        colliding = {**nodes[1], 'config': {'dataset_name': 'Rejected'}}
        invalid = client.post(base + '/workflows', json={**spec, 'nodes': [nodes[0], colliding]})
        assert invalid.status_code == 400 and 'separate' in invalid.text
        preview = client.post(base + '/workflows/preview', json=spec)
        assert preview.status_code == 200, preview.text
        assert len(preview.json()['rows']) == 2
        assert [d['name'] for d in client.get(base + '/datasets').json()] == ['Bronze']
        created = client.post(base + '/workflows', json=spec)
        assert created.status_code == 200, created.text
        run = client.post(base + '/workflows/' + created.json()['id'] + '/run?sync=true').json()
        assert run['status'] == 'completed', run
        by_name = {d['name']: d for d in client.get(base + '/datasets').json()}
        silver, quarantine = by_name['Silver'], by_name['Rejected']
        assert silver['primary_key'] == 'id' and quarantine['primary_key'] is None
        for data, step, role, values in ((silver, 1, 'output', [3, 2]), (quarantine, 0, 'quarantine', [1, 5])):
            receipt = run['steps'][step]['datasets_written'][0]
            assert (receipt['dataset_id'], receipt['revision_id'], receipt['role']) == (data['id'], data['revision_id'], role)
            materialized = client.get(base + '/datasets/' + data['id']).json()['rows']
            assert [r['n'] for r in materialized] == values
            for row in materialized:
                assert row['_lineage'][0]['dataset_id'] == bronze['id']
                assert row['_lineage'][-1]['run_id'] == run['id']
                assert row['_lineage'][-1]['node_id'] == nodes[step]['id']
        assert client.get(other + '/datasets').json() == [foreign]
        replay = client.post(base + '/runs/' + run['id'] + '/replay?sync=true', json={}).json()
        assert replay['status'] == 'completed' and all(step['side_effects_suppressed'] for step in replay['steps'])
        assert {d['id']: d['revision_id'] for d in client.get(base + '/datasets').json()} == {
            d['id']: d['revision_id'] for d in by_name.values()}


def test_append_idempotency_and_latest_dataset_revision(tmp_path):
    from open_kiln.ingestion import Ingestion
    from open_kiln.ontology import Ontology
    from open_kiln.storage import Store
    from open_kiln.workflows import Workflows
    store = Store(tmp_path)
    ingestion = Ingestion(store)
    workflows = Workflows(store, Ontology(store, ingestion), None)
    store.put('workspace', {'id': 'w', 'name': 'Test'})
    original = workflows.materialize('w', 'save', 'run-a', 'Silver', [{'x': 42}], 'append')
    second = workflows.materialize('w', 'save', 'run-b', 'Silver', [{'x': 42}], 'append')
    assert original['dataset_id'] == second['dataset_id']
    assert workflows.materialize('w', 'save', 'run-a', 'Silver', [{'x': 42}], 'append') == original
    current = store.get('dataset', original['dataset_id'], 'w')
    assert current['revision_id'] == second['revision_id'] and current['row_count'] == 2
    assert [r['_lineage'][-1]['row'] for r in store.rows(current['revision_id'])] == [0, 1]
    replaced = workflows.materialize('w', 'save', 'run-c', 'Silver', [{'x': 84}], 'replace')
    assert [r['x'] for r in store.rows(replaced['revision_id'])] == [84]
    merged = workflows.materialize('w', 'save', 'run-d', 'Silver',
                                   [{'x': 7, 'value': 'new'}, {'x': 84, 'value': 'updated'}],
                                   'upsert', primary_key='x')
    rows = store.rows(merged['revision_id'])
    assert [(r['x'], r['value'], r['_lineage'][-1]['row']) for r in rows] == [
        (84, 'updated', 0), (7, 'new', 1)]
