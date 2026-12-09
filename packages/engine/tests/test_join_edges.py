"""Join projections retain left values and a stable null-filled right schema."""
from fastapi.testclient import TestClient
from open_kiln.app import create_app


def test_join_suffixes_never_overwrite_existing_columns_and_unmatched_is_null(tmp_path):
    with TestClient(create_app(tmp_path)) as c:
        w = c.post('/api/v1/workspaces', json={'name': 'Join'}).json()['id']
        base = f'/api/v1/workspaces/{w}'
        left = c.post(base + '/ingest/rows', json={'name': 'L', 'rows': [{'id': 9, 'id_right': 'keep'}, {'id': 10, 'id_right': 'also keep'}]}).json()
        right = c.post(base + '/ingest/rows', json={'name': 'R', 'rows': [{'id': 9, 'right_value': 'matched'}]}).json()
        spec = {'name': 'Join', 'dataset_id': left['id'], 'nodes': [{'id': 'join', 'type': 'join', 'label': 'Join', 'inputs': [], 'config': {'dataset_id': right['id'], 'left_on': 'id', 'right_on': 'id', 'how': 'left'}}]}
        preview = c.post(base + '/workflows/preview', json=spec)
        assert preview.status_code == 200, preview.text
        rows = preview.json()['rows']
        assert rows[0]['id_right'] == 'keep'
        assert rows[0]['id_right_2'] == 9
        assert rows[1]['right_value'] is None and rows[1]['id_right_2'] is None
        spec['nodes'].append({'id': 'missing', 'type': 'filter', 'label': 'Unmatched', 'inputs': ['join'], 'config': {'column': 'right_value', 'operator': 'is_null'}})
        filtered = c.post(base + '/workflows/preview', json=spec)
        assert filtered.status_code == 200, filtered.text
        assert [r['id'] for r in filtered.json()['rows']] == [10]


def test_blank_aggregate_count_counts_rows(tmp_path):
    with TestClient(create_app(tmp_path)) as c:
        w = c.post('/api/v1/workspaces', json={'name': 'Count'}).json()['id']
        base = f'/api/v1/workspaces/{w}'
        data = c.post(base + '/ingest/rows', json={'name': 'L', 'rows': [{'id': 1}, {'id': 2}]}).json()
        preview = c.post(base + '/workflows/preview', json={'name': 'Count', 'dataset_id': data['id'], 'nodes': [{'id': 'count', 'type': 'aggregate', 'label': 'Count', 'inputs': [], 'config': {'group_by': [], 'aggregations': [{'column': '', 'op': 'count', 'as': 'total'}]}}]})
        assert preview.status_code == 200, preview.text
        assert preview.json()['rows'][0]['total'] == 2
