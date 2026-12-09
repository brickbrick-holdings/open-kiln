"""Seeded AI-to-review integration against an explicit local protocol server.

This server verifies wiring and protocol, not live model capability.
"""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from fastapi.testclient import TestClient
from open_kiln.app import create_app


def test_seeded_ai_persists_review_queue_and_audited_human_approval(tmp_path):
    class Provider(BaseHTTPRequestHandler):
        calls = 0
        def do_POST(self):
            request = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            assert self.path == '/v1/chat/completions'
            context = json.loads(request['messages'][-1]['content'].split('Input JSON:\n', 1)[1])
            type(self).calls += 1
            result = {'classification': 'routine', 'confidence': .4 if context['row']['id'] == 'invoice-001' else .99}
            payload = json.dumps({'choices': [{'message': {'content': json.dumps(result)}}], 'usage': {'total_tokens': 24}}).encode()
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
        with TestClient(create_app(tmp_path)) as client:
            settings = client.put('/api/v1/settings/ai', json={'provider': 'local', 'base_url': f'http://127.0.0.1:{server.server_port}/v1', 'model': 'seed-review-contract-model'})
            assert settings.status_code == 200, settings.text
            w = client.post('/api/v1/workspaces', json={'name': 'Seed review'}).json()['id']
            base = f'/api/v1/workspaces/{w}'
            seeded = client.post(base + '/seed').json()
            invoice_type = next(t for t in seeded['object_types'] if t['name'] == 'Invoice')
            initial = client.get(base + '/objects/' + invoice_type['id']).json()['rows']
            assert all(r['classification'] is None and r['confidence'] is None and r['needs_review'] is None for r in initial)
            views = client.get(base + '/views').json()
            review = next(v for v in views if v['kind'] == 'review')
            queue_url = base + '/views/' + review['id'] + '/rows'
            assert client.get(queue_url).json()['total'] == 0
            flow = next(f for f in seeded['workflows'] if f['nodes'][0]['type'] == 'ai_classify')
            run = client.post(base + '/workflows/' + flow['id'] + '/run?sync=true', json={}).json()
            assert run['status'] == 'completed', run
            assert run['steps'][-1]['type'] == 'write_ontology'
            assert client.get(queue_url).json()['total'] == 0
            draft, = client.get(base + '/reviews').json()
            assert draft['record_count'] == len(initial)
            decision = client.post(base + '/reviews/' + draft['id'] + '/approve')
            assert decision.status_code == 200, decision.text
            queued = client.get(queue_url).json()
            assert queued['total'] == 1 and queued['rows'][0]['id'] == 'invoice-001'
            assert queued['rows'][0]['classification'] == 'routine' and queued['rows'][0]['confidence'] == .4
            assert Provider.calls == len(initial)
            monthly = client.get(base + '/roi-summary').json()
            assert monthly['ai_classifications'] == len(initial) and monthly['exceptions_flagged'] == 1
            ontology = client.get(base + '/ontology').json()
            approval = next(a for a in ontology['actions'] if a['name'] == 'Approve triage')
            receipt = client.post(base + '/actions/' + approval['id'] + '/execute', json={'record_id': 'invoice-001', 'parameters': {'needs_review': False}})
            assert receipt.status_code == 200, receipt.text
            assert receipt.json()['status'] == 'pending'
            assert client.post(base + '/reviews/' + receipt.json()['id'] + '/approve').json()['status'] == 'approved'
            assert client.get(queue_url).json()['total'] == 0
            audit = client.get(base + '/audit').json()
            assert any(a.get('action_id') == approval['id'] and a['operation'] == 'action_execute' and a['status'] == 'completed' for a in audit)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
