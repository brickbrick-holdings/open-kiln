"""FastAPI factory shared by source installs, desktop sidecars and tests."""
import hmac
import os
import re
from pathlib import Path
from urllib.parse import urlparse
from fastapi import FastAPI, APIRouter, File, Form, UploadFile, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from . import __version__
from .ai import AI
from .ingestion import Ingestion, parse_file
from .models import WorkspaceSpec, RowsSpec, SourceSpec, ObjectTypeSpec, LinkTypeSpec, ActionTypeSpec, ActionRequest, WorkflowSpec, CompileRequest, ReplayRequest, ViewSpec, AISettings
from .ontology import Ontology
from .security import MAX_BYTES, check_url, env_value, source_headers
from .storage import Store, now, uid
from .workflows import Workflows, filter_row


def public_run(run):
    return {key: value for key, value in run.items() if not key.startswith('_')}


def create_app(data_dir=None, web_dir=None):
    store = Store(data_dir or os.getenv('OPEN_KILN_DATA_DIR', str(Path.home() / '.open-kiln')))
    ingestion = Ingestion(store)
    ontology = Ontology(store, ingestion)
    ingestion.validate_revision = ontology.validate_dataset_revision
    ai = AI(store)
    workflows = Workflows(store, ontology, ai)
    app = FastAPI(title='Open Kiln', version=__version__)
    app.state.store, app.state.ai = store, ai
    token = os.getenv('OPEN_KILN_TOKEN', '')
    origins = ['tauri://localhost', 'http://tauri.localhost', 'https://tauri.localhost'] + [s.strip().rstrip('/') for s in os.getenv('OPEN_KILN_ALLOWED_ORIGINS', '').split(',') if s.strip()]
    app.add_middleware(CORSMiddleware, allow_origins=origins, allow_origin_regex=r'^https?://(localhost|127\.0\.0\.1|\[::1\])(:[0-9]+)?$', allow_credentials=False, allow_methods=['GET', 'POST', 'PUT', 'OPTIONS'], allow_headers=['Authorization', 'Content-Type', 'X-Webhook-Secret'])

    @app.middleware('http')
    async def boundaries(request, call_next):
        path = request.url.path
        if path.startswith('/api/') and request.method != 'OPTIONS':
            host = (request.url.hostname or '').lower()
            server_hosts = {h.strip().lower() for h in os.getenv('OPEN_KILN_SERVER_HOSTS', '').split(',') if h.strip()}
            test_transport = host == 'testserver' and request.client and request.client.host == 'testclient'
            if (not token and host not in ('localhost', '127.0.0.1', '::1') and not test_transport) or (server_hosts and host not in server_hosts and not test_transport):
                return JSONResponse({'detail': 'Request Host is not allowed'}, status_code=403)
            origin = request.headers.get('origin')
            parsed = urlparse(origin or '')
            trusted = origin in origins or (parsed.scheme in ('http', 'https') and parsed.hostname in ('localhost', '127.0.0.1', '::1')) or origin == str(request.base_url).rstrip('/')
            if request.method in ('POST', 'PUT', 'PATCH', 'DELETE') and origin and not trusted:
                return JSONResponse({'detail': 'Request Origin is not allowed'}, status_code=403)
            if token and path != '/api/v1/health' and not hmac.compare_digest(request.headers.get('authorization', ''), 'Bearer ' + token):
                return JSONResponse({'detail': 'Valid bearer token required'}, status_code=401)
            try:
                if int(request.headers.get('content-length', '0')) > MAX_BYTES + 1048576:
                    return JSONResponse({'detail': 'Request body exceeds upload limit'}, status_code=413)
            except ValueError:
                return JSONResponse({'detail': 'Invalid Content-Length'}, status_code=400)
        response = await call_next(request)
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['Cache-Control'] = 'no-store'
        return response

    @app.exception_handler(KeyError)
    async def not_found(request, exc):
        return JSONResponse({'detail': str(exc).strip("'")}, status_code=404)

    @app.exception_handler(ValueError)
    async def invalid(request, exc):
        return JSONResponse({'detail': str(exc)[:1000]}, status_code=400)

    @app.exception_handler(RequestValidationError)
    async def validation(request, exc):
        errors = ['.'.join(str(p) for p in e['loc']) + ': ' + e['msg'] for e in exc.errors()]
        return JSONResponse({'detail': '; '.join(errors)[:1000]}, status_code=422)

    router = APIRouter(prefix='/api/v1')

    def workspace(w):
        return store.get('workspace', w)

    @router.get('/health')
    def health():
        return {'status': 'ok', 'version': __version__}

    @router.get('/workspaces')
    def list_workspaces():
        return store.list('workspace')

    @router.post('/workspaces')
    def create_workspace(spec: WorkspaceSpec):
        return store.put('workspace', {'id': uid(), 'name': spec.name.strip(), 'created_at': now()})

    @router.get('/workspaces/{w}/datasets')
    def datasets(w: str):
        workspace(w)
        return store.list('dataset', w)

    @router.post('/workspaces/{w}/ingest/rows')
    def ingest_rows(w: str, spec: RowsSpec):
        return ingestion.ingest(w, **spec.model_dump())

    @router.post('/workspaces/{w}/ingest/file')
    async def ingest_file(w: str, file: UploadFile = File(...), name: str | None = Form(None)):
        workspace(w)
        data = await file.read(MAX_BYTES + 1)
        label = Path((name or file.filename or 'Dataset').replace('\\', '/')).name
        try:
            rows = parse_file(file.filename, data)
        except ValueError:
            raise
        except Exception:
            raise ValueError('File parsing failed; verify the format and file contents') from None
        return ingestion.ingest(w, label, rows)

    @router.get('/workspaces/{w}/datasets/{d}/revisions')
    def revisions(w: str, d: str):
        store.get('dataset', d, w)
        return [r for r in store.list('revision', w) if r['dataset_id'] == d]

    @router.get('/workspaces/{w}/datasets/{d}')
    def dataset(w: str, d: str, limit: int = 100, offset: int = 0):
        item = store.get('dataset', d, w)
        if not 1 <= limit <= 10000 or offset < 0:
            raise ValueError('Limit must be 1..10000 and offset must be nonnegative')
        rows = store.rows(item['revision_id'])
        return {'dataset': item, 'rows': rows[offset:offset + limit], 'total': len(rows)}

    @router.post('/workspaces/{w}/sources')
    def source_create(w: str, spec: SourceSpec):
        workspace(w)
        cfg = spec.config
        required = {'rest': ['url'], 'sheets': ['url'], 'sqlite': ['path', 'table'], 'postgres': ['dsn_env', 'table'], 'webhook': ['secret_env']}
        if any(not cfg.get(k) for k in required[spec.kind]):
            raise ValueError('Source is missing required configuration fields')
        if cfg.get('mode', 'replace') not in ('replace', 'append', 'upsert'):
            raise ValueError('Invalid source sync mode')
        if spec.kind in ('rest', 'sheets'):
            check_url(cfg['url'])
            source_headers(cfg)
        if spec.kind in ('webhook', 'postgres'):
            ref = cfg['secret_env' if spec.kind == 'webhook' else 'dsn_env']
            if not isinstance(ref, str) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', ref):
                raise ValueError('Use an environment variable name for secrets')
        if spec.kind == 'sqlite':
            from .security import local_path
            local_path(cfg['path'])
        return store.put('source', {'id': uid(), **spec.model_dump(), 'last_sync_at': None, 'last_error': None, 'dataset_id': None, 'sync_state': {}}, w)

    @router.get('/workspaces/{w}/sources')
    def sources(w: str):
        workspace(w)
        return store.list('source', w)

    @router.post('/workspaces/{w}/sources/{s}/sync')
    def sync(w: str, s: str):
        source = store.get('source', s, w)
        try:
            return ingestion.sync(w, source)
        except Exception as exc:
            source['last_error'] = str(exc)[:1000]
            store.put('source', source, w)
            if isinstance(exc, (ValueError, KeyError)):
                raise
            raise ValueError('Source sync failed; verify data format and source configuration') from None

    @router.post('/workspaces/{w}/sources/{s}/webhook')
    async def webhook(w: str, s: str, request: Request):
        source = store.get('source', s, w)
        if source['kind'] != 'webhook':
            raise ValueError('Source is not a webhook')
        expected = env_value(source['config']['secret_env'])
        if not hmac.compare_digest(request.headers.get('x-webhook-secret', ''), expected):
            return JSONResponse({'detail': 'Valid webhook secret required'}, status_code=403)
        body = await request.json()
        rows = body if isinstance(body, list) else body.get('rows', [body]) if isinstance(body, dict) else None
        if not isinstance(rows, list):
            raise ValueError('Webhook body must be object records or {rows:[...]}')
        with store.lock:
            source = store.get('source', s, w)
            cfg = source['config']
            result = ingestion.ingest(w, source['name'], rows, cfg.get('primary_key'), cfg.get('mode', 'upsert' if cfg.get('primary_key') else 'append'), source.get('dataset_id'), source=s)
            source.update(dataset_id=result['id'], last_sync_at=now(), last_error=None, sync_state={'revision_id': result['revision_id'], 'row_count': result['row_count'], 'sync_count': source.get('sync_state', {}).get('sync_count', 0) + 1})
            store.put('source', source, w)
        return result

    @router.get('/workspaces/{w}/ontology')
    def ontology_definitions(w: str):
        workspace(w)
        return {'object_types': store.list('type', w), 'link_types': store.list('link', w), 'actions': store.list('action', w)}

    def save_type(w, spec, ident=None):
        data = spec.model_dump()
        ontology.validate_type(w, data, ident)
        old = store.get('type', ident, w) if ident else None
        item = {'id': ident or uid(), 'workspace_id': w, **data, 'version': old['version'] + 1 if old else 1, 'created_at': old['created_at'] if old else now()}
        store.put('type_version', {**item, 'id': item['id'] + ':' + str(item['version']), 'type_id': item['id']}, w)
        return store.put('type', item, w)

    @router.post('/workspaces/{w}/ontology/types')
    def type_create(w: str, spec: ObjectTypeSpec):
        return save_type(w, spec)

    @router.put('/workspaces/{w}/ontology/types/{ident}')
    def type_update(w: str, ident: str, spec: ObjectTypeSpec):
        return save_type(w, spec, ident)

    @router.post('/workspaces/{w}/ontology/links')
    def link_create(w: str, spec: LinkTypeSpec):
        source = store.get('type', spec.source_type_id, w)
        target = store.get('type', spec.target_type_id, w)
        if spec.source_property not in [p['name'] for p in source['properties']] or spec.target_property not in [p['name'] for p in target['properties']]:
            raise ValueError('Link properties must name mapped ontology properties')
        if spec.cardinality in ('1:1', '1:N'):
            values = [r.get(spec.source_property) for r in ontology.objects(w, spec.source_type_id)]
            if len(values) != len(set(map(str, values))):
                raise ValueError('Link source property must be unique for 1:1 or 1:N')
        if spec.cardinality == '1:1':
            values = [r.get(spec.target_property) for r in ontology.objects(w, spec.target_type_id)]
            if len(values) != len(set(map(str, values))):
                raise ValueError('Link target property must be unique for 1:1')
        ontology.validate_link(spec.model_dump(), ontology.objects(w, spec.source_type_id), ontology.objects(w, spec.target_type_id))
        return store.put('link', {'id': uid(), **spec.model_dump()}, w)

    @router.post('/workspaces/{w}/ontology/actions')
    def action_create(w: str, spec: ActionTypeSpec):
        typ = store.get('type', spec.object_type_id, w)
        if spec.kind == 'webhook':
            check_url(spec.config.get('url', ''))
        elif spec.kind == 'workflow':
            store.get('workflow', spec.config.get('workflow_id', ''), w)
        elif not isinstance(spec.config.get('allowed_properties'), list) or not set(spec.config['allowed_properties']) <= {p['name'] for p in typ['properties']}:
            raise ValueError('Update action requires valid allowed_properties')
        return store.put('action', {'id': uid(), **spec.model_dump()}, w)

    @router.get('/workspaces/{w}/objects/{type_id}')
    def objects(w: str, type_id: str, q: str = '', limit: int = 100):
        if not 1 <= limit <= 10000:
            raise ValueError('Limit must be 1..10000')
        rows = ontology.objects(w, type_id)
        if q:
            rows = [r for r in rows if q.casefold() in ' '.join(str(v) for k, v in r.items() if k != '_lineage').casefold()]
        return {'rows': rows[:limit], 'total': len(rows)}

    @router.get('/workspaces/{w}/objects/{type_id}/{record_id}/links')
    def links(w: str, type_id: str, record_id: str):
        return ontology.links(w, type_id, record_id)

    @router.post('/workspaces/{w}/actions/{action_id}/execute')
    def action_execute(w: str, action_id: str, spec: ActionRequest):
        action = store.get('action', action_id, w)
        typ = store.get('type', action['object_type_id'], w)
        record = next((r for r in ontology.objects(w, typ['id']) if str(r[typ['primary_key']]) == spec.record_id), None)
        if record is None:
            raise KeyError('object not found')
        try:
            if action['kind'] == 'update':
                result = ontology.update(w, action, spec.record_id, spec.parameters)
            elif action['kind'] == 'workflow':
                flow = store.get('workflow', action['config']['workflow_id'], w)
                result = public_run(workflows.run(w, flow))
                if result['status'] == 'failed':
                    raise ValueError('Action workflow failed: ' + result.get('error', 'unknown error'))
            else:
                from .security import request_json
                body, _ = request_json(action['config']['url'], 'POST', {'record': record, 'parameters': spec.parameters})
                result = {'response': body.decode('utf-8')[:10000]}
            receipt = store.audit(w, 'action_execute', action_id=action_id, record_id=spec.record_id, status='completed', result=result)
            return {'id': receipt['id'], 'status': 'completed', 'result': result}
        except Exception as exc:
            store.audit(w, 'action_execute', action_id=action_id, record_id=spec.record_id, status='failed', error=str(exc)[:1000])
            raise

    @router.get('/workspaces/{w}/workflows')
    def list_workflows(w: str):
        workspace(w)
        return store.list('workflow', w)

    def save_workflow(w, spec, ident=None):
        data = spec.model_dump()
        workflows.validate(w, data)
        old = store.get('workflow', ident, w) if ident else None
        item = {'id': ident or uid(), 'workspace_id': w, **data, 'version': old['version'] + 1 if old else 1, 'created_at': old['created_at'] if old else now(), 'updated_at': now()}
        store.put('workflow_version', {**item, 'id': item['id'] + ':' + str(item['version']), 'workflow_id': item['id']}, w)
        return store.put('workflow', item, w)

    @router.post('/workspaces/{w}/workflows')
    def workflow_create(w: str, spec: WorkflowSpec):
        return save_workflow(w, spec)

    @router.post('/workspaces/{w}/workflows/compile')
    def compile_workflow(w: str, spec: CompileRequest):
        data = store.get('dataset', spec.dataset_id, w)
        try:
            result = ai.compile(w, spec.prompt, data)
            workflows.validate(w, result)
            return result
        except (ValueError, KeyError):
            raise
        except Exception:
            raise ValueError('Provider returned an invalid workflow response') from None

    @router.post('/workspaces/{w}/workflows/preview')
    def preview(w: str, spec: WorkflowSpec):
        return workflows.run(w, spec.model_dump(), preview=True)

    @router.put('/workspaces/{w}/workflows/{ident}')
    def workflow_update(w: str, ident: str, spec: WorkflowSpec):
        return save_workflow(w, spec, ident)

    @router.post('/workspaces/{w}/workflows/{ident}/run')
    def workflow_run(w: str, ident: str):
        return public_run(workflows.run(w, store.get('workflow', ident, w)))

    @router.get('/workspaces/{w}/runs')
    def runs(w: str):
        workspace(w)
        return [{k: v for k, v in public_run(r).items() if k != 'steps'} | {'step_count': len(r['steps'])} for r in reversed(store.list('run', w))]

    @router.get('/workspaces/{w}/runs/{ident}')
    def run_detail(w: str, ident: str):
        return public_run(store.get('run', ident, w))

    @router.post('/workspaces/{w}/runs/{ident}/replay')
    def replay(w: str, ident: str, spec: ReplayRequest):
        old = store.get('run', ident, w)
        return public_run(workflows.run(w, old['_workflow'], replay=old, fresh=spec.fresh))

    @router.get('/workspaces/{w}/audit')
    def audit(w: str):
        workspace(w)
        return list(reversed(store.list('audit', w)))

    @router.get('/workspaces/{w}/views')
    def views(w: str):
        workspace(w)
        return store.list('view', w)

    @router.post('/workspaces/{w}/views')
    def view_create(w: str, spec: ViewSpec):
        store.get('type', spec.object_type_id, w)
        return store.put('view', {'id': uid(), **spec.model_dump()}, w)

    @router.get('/workspaces/{w}/views/{ident}/rows')
    def view_rows(w: str, ident: str):
        view = store.get('view', ident, w)
        rows = ontology.objects(w, view['object_type_id'])
        cfg = view['config']
        for criterion in cfg.get('filters', []):
            rows = [r for r in rows if filter_row(r, criterion)]
        if view['kind'] == 'review':
            rows = [r for r in rows if r.get(cfg.get('review_column', 'needs_review')) is True]
        return {'rows': rows, 'total': len(rows)}

    @router.get('/settings/ai')
    def settings():
        return ai.public_settings()

    @router.put('/settings/ai')
    def settings_update(spec: AISettings):
        return ai.save(spec.model_dump())

    @router.post('/workspaces/{w}/seed')
    def seed(w: str):
        workspace(w)
        with store.lock:
            try:
                marker = store.get('seed', w, w)
                return {'datasets': [store.get('dataset', d, w) for d in marker['datasets']], 'object_types': [store.get('type', t, w) for t in marker['types']], 'workflows': [store.get('workflow', f, w) for f in marker['workflows']]}
            except KeyError:
                pass
            from .seed import seed_workspace
            return seed_workspace(w, store, ingestion, save_type, save_workflow)

    app.include_router(router)
    static = Path(web_dir or os.getenv('OPEN_KILN_WEB_DIR', '')) if web_dir or os.getenv('OPEN_KILN_WEB_DIR') else None
    if static:
        static = static.resolve(strict=True)
        @app.get('/{path:path}')
        def spa(path: str):
            if path.startswith('api/'):
                return JSONResponse({'detail': 'Not Found'}, status_code=404)
            candidate = (static / path).resolve()
            if not candidate.is_relative_to(static):
                return JSONResponse({'detail': 'Not Found'}, status_code=404)
            return FileResponse(candidate if candidate.is_file() else static / 'index.html')
    return app


app = create_app()
