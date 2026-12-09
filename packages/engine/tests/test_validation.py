"""Malformed IR and fuzzy relations fail before persisted mutations."""
import pytest
from fastapi.testclient import TestClient
from open_kiln.app import create_app


def create_type(c, base, name, rows):
    data = c.post(base + '/ingest/rows', json={'name': name, 'rows': rows}).json()
    typ = c.post(base + '/ontology/types', json={'name': name, 'dataset_id': data['id'], 'primary_key': 'id', 'properties': [{'name': 'id', 'source_column': 'id', 'type': 'string'}, {'name': 'label', 'source_column': 'label', 'type': 'string'}]}).json()
    return data, typ


def test_ambiguous_fuzzy_one_to_one_is_rejected(tmp_path):
    with TestClient(create_app(tmp_path)) as c:
        w = c.post('/api/v1/workspaces', json={'name': 'Links'}).json()['id']
        base = f'/api/v1/workspaces/{w}'
        _, a = create_type(c, base, 'A', [{'id': 'a', 'label': 'Acme'}])
        _, b = create_type(c, base, 'B', [{'id': 'b', 'label': 'Acme'}, {'id': 'c', 'label': 'Acmee'}])
        result = c.post(base + '/ontology/links', json={'name': 'Fuzzy', 'source_type_id': a['id'], 'target_type_id': b['id'], 'source_property': 'label', 'target_property': 'label', 'cardinality': '1:1', 'match': 'fuzzy', 'threshold': .8})
        assert result.status_code == 400, result.text


def test_action_and_ingest_preserve_existing_relationship_cardinality(tmp_path):
    with TestClient(create_app(tmp_path)) as c:
        w = c.post('/api/v1/workspaces', json={'name': 'Links'}).json()['id']
        base = f'/api/v1/workspaces/{w}'
        _, a = create_type(c, base, 'A', [{'id': 'a', 'label': 'Acme'}])
        data, b = create_type(c, base, 'B', [{'id': 'b', 'label': 'Acme'}, {'id': 'c', 'label': 'Other'}])
        link = c.post(base + '/ontology/links', json={'name': 'Fuzzy', 'source_type_id': a['id'], 'target_type_id': b['id'], 'source_property': 'label', 'target_property': 'label', 'cardinality': '1:1', 'match': 'fuzzy', 'threshold': .8})
        assert link.status_code == 200, link.text
        action = c.post(base + '/ontology/actions', json={'name': 'Relabel', 'object_type_id': b['id'], 'kind': 'update', 'execution_mode': 'auto', 'config': {'allowed_properties': ['label']}}).json()
        result = c.post(base + '/actions/' + action['id'] + '/execute', json={'record_id': 'c', 'parameters': {'label': 'Acmee'}})
        assert result.status_code == 400, result.text
        result = c.post(base + '/ingest/rows', json={'name': 'B', 'dataset_id': data['id'], 'rows': [{'id': 'b', 'label': 'Acme'}, {'id': 'c', 'label': 'Acmee'}]})
        assert result.status_code == 400, result.text
        persisted = c.get(base + '/datasets/' + data['id']).json()['rows']
        assert persisted[1]['label'] == 'Other'


@pytest.mark.parametrize('typ,config', [('ai_classify', {'source_column': 'text', 'prompt': 'Route', 'labels': 1, 'threshold': .8}), ('aggregate', {'group_by': 'bad', 'aggregations': []}), ('join', {'dataset_id': 2, 'left_on': [], 'right_on': 'id', 'how': 'left'}), ('ai_extract', {'source_column': 'text', 'prompt': 'Extract', 'output_schema': {'type': 'invalid'}})])
def test_malformed_node_config_is_bounded_client_error(tmp_path, typ, config):
    with TestClient(create_app(tmp_path), raise_server_exceptions=False) as c:
        w = c.post('/api/v1/workspaces', json={'name': 'Validation'}).json()['id']
        base = f'/api/v1/workspaces/{w}'
        d = c.post(base + '/ingest/rows', json={'name': 'D', 'rows': [{'id': 1, 'text': 'hello'}]}).json()
        result = c.post(base + '/workflows', json={'name': 'Invalid', 'dataset_id': d['id'], 'nodes': [{'id': 'bad', 'type': typ, 'label': 'Bad', 'inputs': [], 'config': config}]})
        assert result.status_code in (400, 422), result.text
        assert isinstance(result.json()['detail'], str)
