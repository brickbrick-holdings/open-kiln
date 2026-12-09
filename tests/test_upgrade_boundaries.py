"""Public extension and access contracts for embedding the engine."""
import json
import os
import subprocess
import sys
from copy import deepcopy
from fastapi.testclient import TestClient
import pytest

from open_kiln.ai import AI
from open_kiln.app import create_app
from open_kiln.models import WorkflowSpec
from open_kiln.storage import Store, StoreProtocol
from open_kiln.structured import openai_schema


def test_factory_import_does_not_open_a_data_directory(tmp_path):
    location = tmp_path / 'unused'
    subprocess.run([sys.executable, '-c', 'import open_kiln.app'], check=True,
                   env={**os.environ, 'OPEN_KILN_DATA_DIR': str(location)})
    assert not location.exists()
    assert isinstance(Store(tmp_path / 'injected'), StoreProtocol)


def test_openai_closed_and_open_schemas():
    schema = {'type':'object','properties':{'items':{'type':'array','items':{
        'type':'object','properties':{'label':{'type':'string'}},'additionalProperties':False}}},
        'required':['items'],'additionalProperties':False}
    original = deepcopy(schema)
    strict, wire = openai_schema(schema)
    assert strict and schema == original
    assert wire['properties']['items']['items']['properties']['label']['type'] == ['string','null']
    assert wire['properties']['items']['items']['required'] == ['label']
    assert not openai_schema(WorkflowSpec.model_json_schema())[0]
    assert not openai_schema({'type':'object','additionalProperties':{'type':'integer'}})[0]


@pytest.mark.parametrize('provider', ['openai','anthropic','gemini'])
@pytest.mark.parametrize('open_schema', [False, True])
def test_provider_wire_and_workspace_hooks(tmp_path, monkeypatch, provider, open_schema):
    from open_kiln import ai as module
    schema = {'type':'object','properties':{'count':{'type':'integer'}},'additionalProperties':open_schema}
    sent = []
    class Meter:
        events = []
        def before_call(self, workspace, provider, model, est_tokens):
            self.events.append(('start', workspace))
        def resolve_credentials(self, workspace, provider):
            return {'provider':provider,'api_key':'fixture','base_url':'https://example.org/api'}
        def after_call(self, workspace, trace, usage, cache_hit):
            self.events.append(('cached' if cache_hit else 'metered', workspace))
    def deliver(url, method, body, headers, **kwargs):
        sent.append(body)
        if provider == 'openai':
            form = body['response_format']['json_schema']
            assert form['strict'] == (not open_schema)
            if not open_schema:
                assert form['schema']['required'] == ['count']
            result = {'choices':[{'message':{'content':'{}' if open_schema else '{"count":null}'}}]}
        elif provider == 'anthropic':
            assert body['tools'][0]['input_schema'] == schema
            result = {'content':[{'type':'tool_use','name':'structured_output','input':{}}]}
        else:
            assert body['generationConfig']['responseJsonSchema'] == schema
            result = {'candidates':[{'content':{'parts':[{'text':'{}'}]}}]}
        return json.dumps(result).encode(), {}
    monkeypatch.setattr(module, 'request_json', deliver)
    store, hook = Store(tmp_path), Meter()
    engine = AI(store, hook=hook)
    store.set_setting('ai', {'provider':provider,'model':'fixture','base_url':'https://example.org/api'}, workspace='a')
    assert engine.settings('b')['provider'] == 'local'
    assert engine.generate('a','count',schema)[0] == {}
    assert engine.generate('a','count',schema)[1]['cache_hit']
    assert len(sent) == 1
    assert hook.events == [('start','a'),('metered','a'),('cached','a')]


def test_webhook_secret_is_independent_and_bounded(tmp_path, monkeypatch):
    monkeypatch.setenv('OPEN_KILN_TOKEN','engine-fixture')
    monkeypatch.setenv('HOOK_FIXTURE','source-fixture')
    authenticated = {'Authorization':'Bearer engine-fixture'}
    with TestClient(create_app(tmp_path)) as client:
        w = client.post('/api/v1/workspaces', json={'name':'Hooks'}, headers=authenticated).json()['id']
        base = f'/api/v1/workspaces/{w}/sources'
        sid = client.post(base, json={'name':'Inbox','kind':'webhook','config':{'secret_env':'HOOK_FIXTURE'}}, headers=authenticated).json()['id']
        endpoint = f'{base}/{sid}/webhook'
        for headers in ({}, authenticated, {'X-Webhook-Secret':'wrong'}):
            assert client.post(endpoint,json=[{'a':1}],headers=headers).status_code == 401
        assert client.post(endpoint,json=[{'a':1}],headers={'X-Webhook-Secret':'source-fixture'}).json()['row_count'] == 1
        assert client.get(base).status_code == 401
        for _ in range(56):
            assert client.post(endpoint,json={}).status_code == 401
        assert client.post(endpoint,json={},headers={'X-Webhook-Secret':'source-fixture'}).status_code == 429


def test_scoped_delete_and_referential_integrity(tmp_path):
    with TestClient(create_app(tmp_path)) as c:
        def workspace(name):
            return '/api/v1/workspaces/' + c.post('/api/v1/workspaces', json={'name':name}).json()['id']
        a,b = workspace('a'),workspace('b')
        dataset = c.post(a+'/ingest/rows', json={'name':'Invoices','rows':[{'id':'a'}]}).json()
        typ = c.post(a+'/ontology/types',json={'name':'Invoice','primary_key':'id','dataset_id':dataset['id'],
            'properties':[{'name':'id','source_column':'id','type':'string','required':True}]}).json()
        endpoint = '/datasets/' + dataset['id']
        assert c.delete(b+endpoint).status_code == 404
        assert c.delete(a+endpoint).status_code == 409
        assert c.delete(a+'/ontology/types/'+typ['id']).status_code == 204
        assert c.delete(a+endpoint).status_code == 204
        assert c.delete(a).status_code == 204
        assert c.get(a+'/datasets').status_code == 404
        assert c.get(b+'/datasets').json() == []


def test_each_workbench_definition_can_be_removed_in_dependency_order(tmp_path):
    with TestClient(create_app(tmp_path)) as c:
        workspace = c.post('/api/v1/workspaces', json={'name':'Delete all'}).json()['id']
        base = f'/api/v1/workspaces/{workspace}'
        assert c.post(base+'/seed').is_success
        source = c.post(base+'/sources', json={'name':'Hook','kind':'webhook','config':{'secret_env':'KILN_TEST_SOURCE'}}).json()
        assert c.delete(base+'/sources/'+source['id']).status_code == 204
        defs = c.get(base+'/ontology').json()
        for path, items in [('views',c.get(base+'/views').json()),('ontology/actions',defs['actions']),
                            ('ontology/links',defs['link_types']),('workflows',c.get(base+'/workflows').json()),
                            ('ontology/types',defs['object_types']),('datasets',c.get(base+'/datasets').json())]:
            assert items
            for item in items:
                assert c.delete(f"{base}/{path}/{item['id']}").status_code == 204
        assert not any(c.get(base+'/ontology').json().values())
        assert c.delete(base).status_code == 204
