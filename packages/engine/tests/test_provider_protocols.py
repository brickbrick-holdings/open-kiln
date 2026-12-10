"""Real HTTP protocol contracts; these are not live hosted-model validation."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import pytest
from fastapi.testclient import TestClient
from open_kiln.app import create_app


@pytest.mark.parametrize('provider', ['local', 'openai', 'anthropic', 'gemini', 'deepseek', 'openrouter'])
def test_real_adapter_and_fresh_replay_keep_pinned_rows_bypass_cache(tmp_path, monkeypatch, provider):
    class Handler(BaseHTTPRequestHandler):
        calls = 0
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            type(self).calls += 1
            output = {'amount': type(self).calls}
            if provider == 'anthropic':
                assert self.path == '/v1/messages'
                assert self.headers['x-api-key'] == 'test-only-provider-key'
                assert body['tool_choice']['name'] == 'structured_output'
                response = {'content': [{'type': 'tool_use', 'name': 'structured_output', 'input': output}], 'usage': {'input_tokens': 12, 'output_tokens': 4}}
            elif provider == 'gemini':
                assert self.path == '/v1/models/contract-model:generateContent'
                assert self.headers['x-goog-api-key'] == 'test-only-provider-key'
                assert body['generationConfig']['responseMimeType'] == 'application/json'
                response = {'candidates': [{'content': {'parts': [{'text': json.dumps(output)}]}}], 'usageMetadata': {'totalTokenCount': 16}}
            else:
                assert self.path == '/v1/chat/completions'
                if provider == 'deepseek':
                    assert body['response_format'] == {'type': 'json_object'}
                    assert body['max_tokens'] == 4096 and 'max_completion_tokens' not in body
                    assert 'JSON Schema' in body['messages'][0]['content']
                else:
                    assert body['response_format']['type'] == 'json_schema'
                    if provider == 'openrouter':
                        assert body['provider'] == {'require_parameters': True}
                if provider in ('deepseek', 'openrouter'):
                    assert self.headers['Authorization'] == 'Bearer test-only-provider-key'
                response = {'choices': [{'message': {'content': json.dumps(output)}}], 'usage': {'prompt_tokens': 12, 'completion_tokens': 4, 'total_tokens': 16}}
            payload = json.dumps(response).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(payload)
        def log_message(self, *_):
            pass
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv('OPEN_KILN_ALLOWED_HOSTS', '127.0.0.1')
    try:
        with TestClient(create_app(tmp_path)) as c:
            settings = c.put('/api/v1/settings/ai', json={'provider': provider, 'base_url': f'http://127.0.0.1:{server.server_port}/v1', 'model': 'contract-model', 'api_key': 'test-only-provider-key'})
            assert settings.status_code == 200, settings.text
            assert settings.json()['api_key_configured'] and 'test-only-provider-key' not in settings.text
            w = c.post('/api/v1/workspaces', json={'name': 'Providers'}).json()['id']
            base = f'/api/v1/workspaces/{w}'
            d = c.post(base + '/ingest/rows', json={'name': 'Text', 'rows': [{'id': 1, 'text': 'Original input'}]}).json()
            flow = c.post(base + '/workflows', json={'name': 'Extract', 'dataset_id': d['id'], 'nodes': [{'id': 'extract', 'type': 'ai_extract', 'label': 'Extract', 'inputs': [], 'config': {'source_column': 'text', 'prompt': 'Extract amount', 'output_schema': {'type': 'object', 'properties': {'amount': {'type': 'number'}}, 'required': ['amount'], 'additionalProperties': False}}}]}).json()
            original = c.post(base + '/workflows/' + flow['id'] + '/run?sync=true').json()
            assert original['status'] == 'completed', original
            assert original['steps'][0]['output'][0]['amount'] == 1
            c.post(base + '/ingest/rows', json={'name': 'Text', 'dataset_id': d['id'], 'rows': [{'id': 1, 'text': 'Changed input'}]})
            replay = c.post(base + '/runs/' + original['id'] + '/replay?sync=true', json={'fresh': True}).json()
            assert replay['status'] == 'completed', replay
            assert replay['replayed_from'] == original['id']
            assert replay['input_revision_id'] == original['input_revision_id']
            assert replay['steps'][0]['output'][0]['text'] == 'Original input'
            assert replay['steps'][0]['output'][0]['amount'] == 2
            if provider in ('deepseek', 'openrouter'):
                assert replay['steps'][0]['usage'] == {'input_tokens': 12, 'output_tokens': 4, 'total_tokens': 16}
            assert Handler.calls == 2
            assert replay['steps'][0]['ai_calls'][0]['cache_hit'] is False
            assert 'test-only-provider-key' not in json.dumps(replay)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
