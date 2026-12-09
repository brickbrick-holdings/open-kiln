"""Output schemas use local definitions and never require a retrieval transport."""
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from open_kiln.ai import AI, AIError
from open_kiln.app import create_app
from open_kiln.structured import omit_optional_nulls, output_validator


def test_local_schema_definitions_and_optional_nulls():
    schema = {
        'type': 'object', '$defs': {'entry': {'type': 'object', 'properties': {
            'amount': {'$ref': '#/$defs/amount'}}, 'additionalProperties': False}, 'amount': {'type': 'number'}},
        'properties': {'entries': {'type': 'array', 'items': {'$ref': '#/$defs/entry'}}},
        # This is a literal JSON example, not a schema reference.
        'examples': [{'$ref': 'an-example-label'}],
    }
    validator = output_validator(schema)
    assert validator.is_valid({'entries': [{'amount': 5}]})
    assert not validator.is_valid({'entries': [{'amount': 'five'}]})
    assert omit_optional_nulls({'entries': [{'amount': None}]}, schema, validator) == {'entries': [{}]}


@pytest.mark.parametrize('reference', ['$ref', '$dynamicRef'])
def test_missing_schema_document_is_rejected_before_workflow_save(tmp_path, reference):
    with TestClient(create_app(tmp_path)) as client:
        workspace = client.post('/api/v1/workspaces', json={'name': 'Local schemas'}).json()['id']
        prefix = f'/api/v1/workspaces/{workspace}'
        dataset = client.post(prefix + '/ingest/rows', json={'name': 'Input', 'rows': [{'text': 'example'}]}).json()
        schema = {'type': 'object', 'properties': {'result': {'anyOf': [{reference: 'missing-definition.json'}]}}}
        flow = {'name': 'Extract structured data', 'dataset_id': dataset['id'], 'nodes': [
            {'type': 'ai_extract', 'id': 'extract', 'label': 'Extract', 'inputs': [], 'config': {
                'source_column': 'text', 'prompt': 'Extract fields', 'output_schema': schema}},
        ]}
        response = client.post(prefix + '/workflows', json=flow)
        assert response.status_code == 400
        assert client.get(prefix + '/workflows').json() == []


def test_existing_workflow_schema_is_checked_before_cache_or_provider():
    store = Mock()
    store.setting.side_effect = lambda key, default, **kwargs: default
    hook = Mock()
    schema = {'type': 'object', 'properties': {'field': {'$ref': 'missing-definition.json'}}}
    with pytest.raises(AIError, match='resolve within the supplied schema'):
        AI(store, hook).generate('workspace', 'Extract a field', schema)
    store.cache.assert_not_called()
    hook.resolve_credentials.assert_not_called()
