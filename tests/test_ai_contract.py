"""Exercise the real local-provider HTTP adapter against a contract server.

This verifies protocol/validation/cache behavior; it is not live model evidence.
"""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from fastapi.testclient import TestClient
from open_kiln.app import create_app


def test_classification_is_validated_traced_cached_and_model_scoped(tmp_path):
    class Provider(BaseHTTPRequestHandler):
        calls = 0
        bad = False

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            assert self.path == '/v1/chat/completions'
            assert body['response_format']['type'] == 'json_schema'
            type(self).calls += 1
            output = {'classification': 'not-an-allowed-label' if self.bad else 'billing', 'confidence': 0.6}
            payload = json.dumps({'choices': [{'message': {'content': json.dumps(output)}}],
                                  'usage': {'prompt_tokens': 20, 'completion_tokens': 8, 'total_tokens': 28}}).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(('127.0.0.1', 0), Provider)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with TestClient(create_app(data_dir=tmp_path)) as client:
            provider = {'provider': 'local', 'base_url': f'http://127.0.0.1:{server.server_port}/v1', 'model': 'contract-model'}
            settings = client.put('/api/v1/settings/ai', json=provider)
            assert settings.status_code < 300, settings.text
            assert 'api_key' not in settings.json()
            w = client.post('/api/v1/workspaces', json={'name': 'AI contract'}).json()['id']
            base = f'/api/v1/workspaces/{w}'
            dataset = client.post(f'{base}/ingest/rows', json={
                'name': 'Incoming', 'rows': [{'id': 1, 'text': 'Question about an invoice'}]}).json()
            workflow = client.post(f'{base}/workflows', json={
                'name': 'Route incoming', 'dataset_id': dataset['id'], 'nodes': [{
                    'id': 'route', 'label': 'Classify', 'type': 'ai_classify', 'inputs': [],
                    'config': {'source_column': 'text', 'prompt': 'Route the message',
                               'labels': ['billing', 'other'], 'threshold': 0.8}}]}).json()
            target = f'{base}/workflows/{workflow["id"]}/run?sync=true'
            first = client.post(target, json={}).json()
            assert first['status'] == 'completed', first
            output = first['steps'][0]['output'][0]
            assert output['classification'] == 'billing'
            assert output['needs_review'] is True
            trace = first['steps'][0]['ai_calls'][0]
            assert trace['model'] == 'contract-model'
            assert trace['usage']['total_tokens'] == 28
            assert trace['input_lineage']
            assert trace['prompt']
            assert trace['latency_ms'] >= 0
            second = client.post(target, json={}).json()
            assert second['status'] == 'completed', second
            assert second['steps'][0]['ai_calls'][0]['cache_hit'] is True
            assert Provider.calls == 1
            provider['model'] = 'different-contract-model'
            assert client.put('/api/v1/settings/ai', json=provider).status_code < 300
            third = client.post(target, json={}).json()
            assert third['status'] == 'completed', third
            assert Provider.calls == 2
            Provider.bad = True
            provider['model'] = 'invalid-output-contract-model'
            assert client.put('/api/v1/settings/ai', json=provider).status_code < 300
            invalid = client.post(target, json={}).json()
            assert invalid['status'] == 'failed'
            assert invalid['steps'][0]['output'] == []
            assert invalid['steps'][0]['error']
            assert invalid['steps'][0]['ai_calls'][0]['prompt']
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
