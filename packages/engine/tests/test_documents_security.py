"""Document extraction and actual network peer validation regression tests."""
import io
import socket
import threading
from email.message import EmailMessage
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from fastapi.testclient import TestClient
from open_kiln.app import create_app
from open_kiln.security import request_json


def test_email_file_materializes_headers_and_message_text(tmp_path):
    mail = EmailMessage()
    mail['Subject'] = 'Invoice follow-up'
    mail['From'] = 'ops@agency.example'
    mail['To'] = 'finance@client.example'
    mail.set_content('Please review invoice 1250.')
    with TestClient(create_app(tmp_path)) as client:
        w = client.post('/api/v1/workspaces', json={'name': 'Documents'}).json()['id']
        base = f'/api/v1/workspaces/{w}'
        result = client.post(base + '/ingest/file', files={'file': ('message.eml', mail.as_bytes())})
        assert result.status_code == 200, result.text
        row = client.get(base + '/datasets/' + result.json()['id']).json()['rows'][0]
        assert row['subject'] == 'Invoice follow-up' and 'invoice 1250' in row['text']


def test_pdf_file_extracts_actual_page_text(tmp_path):
    from pypdf import PdfWriter
    from pypdf.generic import DictionaryObject, NameObject, DecodedStreamObject
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    font = DictionaryObject({NameObject('/Type'): NameObject('/Font'), NameObject('/Subtype'): NameObject('/Type1'), NameObject('/BaseFont'): NameObject('/Helvetica')})
    page[NameObject('/Resources')] = DictionaryObject({NameObject('/Font'): DictionaryObject({NameObject('/F1'): writer._add_object(font)})})
    stream = DecodedStreamObject()
    stream.set_data(b'BT /F1 12 Tf 72 700 Td (Invoice total 1250) Tj ET')
    page[NameObject('/Contents')] = writer._add_object(stream)
    output = io.BytesIO()
    writer.write(output)
    with TestClient(create_app(tmp_path)) as client:
        w = client.post('/api/v1/workspaces', json={'name': 'Documents'}).json()['id']
        base = f'/api/v1/workspaces/{w}'
        result = client.post(base + '/ingest/file', files={'file': ('invoice.pdf', output.getvalue())})
        assert result.status_code == 200, result.text
        row = client.get(base + '/datasets/' + result.json()['id']).json()['rows'][0]
        assert row['page'] == 1 and 'Invoice total 1250' in row['text']


def test_rebinding_hostname_connects_only_to_validated_peer(monkeypatch):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(self.headers['Host'].encode())
        def log_message(self, *_):
            pass
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    original, resolutions = socket.getaddrinfo, []
    def dns(host, port, *args, **kwargs):
        if host in ('rebinding.example', b'rebinding.example'):
            resolutions.append(host)
            return original('127.0.0.1' if len(resolutions) == 1 else '192.0.2.1', port, *args, **kwargs)
        return original(host, port, *args, **kwargs)
    monkeypatch.setenv('OPEN_KILN_ALLOWED_HOSTS', 'rebinding.example')
    monkeypatch.setattr(socket, 'getaddrinfo', dns)
    try:
        data, _ = request_json(f'http://rebinding.example:{server.server_port}/')
        assert data.decode() == f'rebinding.example:{server.server_port}'
        assert len(resolutions) == 1
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
