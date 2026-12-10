"""FastAPI factory shared by source installs, desktop sidecars and tests."""
import hmac
import json
import time
from collections import deque
from contextlib import asynccontextmanager
import os
import re
from pathlib import Path
from urllib.parse import urlparse
from typing import Literal
from fastapi import FastAPI, APIRouter, File, Form, UploadFile, Request, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from . import __version__
from .ai import AI
from .ingestion import Ingestion, parse_file
from .models import WorkspaceSpec, RowsSpec, SourceSpec, ObjectTypeSpec, LinkTypeSpec, ActionTypeSpec, ActionRequest, WorkflowSpec, CompileRequest, ReplayRequest, ViewSpec, AISettings
from .ontology import Ontology
from .lineage import workspace_lineage
from .reference import reference_router
from .security import MAX_BYTES, check_url, env_value, source_headers
from .storage import Store, StoreProtocol, now, uid
from .jobs import JobRunner
from .scheduler import Scheduler, SchedulerBackend, LocalSchedulerBackend
from .workflows import Workflows, filter_row


def public_run(run):
    return {key: value for key, value in run.items() if not key.startswith('_')}


def create_app(data_dir=None, web_dir=None, *, store: StoreProtocol | None = None, auth_middleware=None,
               ai_hook=None, extra_routers=None, scheduler_backend: SchedulerBackend | None = None):
    if store is None:
        store = Store(data_dir or os.getenv('OPEN_KILN_DATA_DIR', str(Path.home() / '.open-kiln')))
    ingestion = Ingestion(store)
    ontology = Ontology(store, ingestion)
    ingestion.validate_revision = ontology.validate_dataset_revision
    ai = AI(store, hook=ai_hook)
    workflows = Workflows(store, ontology, ai)
    jobs = JobRunner(store)
    def submit_trigger(w, flow, event):
        flow = effective_flow(flow, event.get('draft_only', False))
        trigger = event['trigger']
        revision = {trigger['dataset_id']: event['identity']} if trigger['type'] == 'on_ingest' else None
        record = workflows.prepare(w, flow, trigger_source=trigger['type'], input_revisions=revision)
        record.update(id=event['id'], _trigger_ancestry=event['ancestry'])
        record['trigger_context'] = ({'dataset_id': trigger['dataset_id'], 'revision_id': event['identity']}
                                     if revision else {'scheduled_at': event['identity']})
        jobs.submit('run', w, record, lambda: workflows.run(w, flow, prepared=record))

    if scheduler_backend is None and isinstance(store, Store):
        scheduler_backend = LocalSchedulerBackend(store)
    scheduler = Scheduler(store, scheduler_backend, submit_trigger)
    ingestion.notify_scheduler = scheduler.notify

    @asynccontextmanager
    async def lifespan(application):
        async with jobs.lifespan(application):
            scheduler.start()
            try:
                yield
            finally:
                import asyncio
                await asyncio.to_thread(scheduler.stop)

    app = FastAPI(docs_url='/api-docs', title='Open Kiln', version=__version__, lifespan=lifespan)
    app.state.jobs = jobs
    app.state.scheduler = scheduler
    webhook_windows = {}
    app.state.store, app.state.ai = store, ai
    token = os.getenv('OPEN_KILN_TOKEN', '')
    origins = ['tauri://localhost', 'http://tauri.localhost', 'https://tauri.localhost'] + [s.strip().rstrip('/') for s in os.getenv('OPEN_KILN_ALLOWED_ORIGINS', '').split(',') if s.strip()]
    app.add_middleware(CORSMiddleware, allow_origins=origins, allow_origin_regex=r'^https?://(localhost|127\.0\.0\.1|\[::1\])(:[0-9]+)?$', allow_credentials=False, allow_methods=['GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS'], allow_headers=['Authorization', 'Content-Type', 'X-Webhook-Secret', 'MCP-Protocol-Version', 'X-Open-Kiln-Workspace'])

    @app.middleware('http')
    async def boundaries(request, call_next):
        path = request.url.path
        is_mcp = path.rstrip('/') == '/mcp'
        if (path.startswith('/api/') or is_mcp) and request.method != 'OPTIONS':
            host = (request.url.hostname or '').lower()
            server_hosts = {h.strip().lower() for h in os.getenv('OPEN_KILN_SERVER_HOSTS', '').split(',') if h.strip()}
            test_transport = host == 'testserver' and request.client and request.client.host == 'testclient'
            if (not token and auth_middleware is None and host not in ('localhost', '127.0.0.1', '::1') and not test_transport) or (server_hosts and host not in server_hosts and not test_transport):
                return JSONResponse({'detail': 'Request Host is not allowed'}, status_code=403)
            origin = request.headers.get('origin')
            parsed = urlparse(origin or '')
            trusted = origin in origins or (parsed.scheme in ('http', 'https') and parsed.hostname in ('localhost', '127.0.0.1', '::1')) or origin == str(request.base_url).rstrip('/')
            if (is_mcp or request.method in ('POST', 'PUT', 'PATCH', 'DELETE')) and origin and not trusted:
                return JSONResponse({'detail': 'Request Origin is not allowed'}, status_code=403)
            is_webhook = request.method == 'POST' and re.fullmatch(r'/api/v1/workspaces/[^/]+/sources/[^/]+/webhook', path)
            if auth_middleware is None and token and not is_webhook and path != '/api/v1/health' and not hmac.compare_digest(request.headers.get('authorization', '').encode(), ('Bearer ' + token).encode()):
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

    @router.get('/workspaces/{w}/lineage')
    def lineage(w: str):
        return workspace_lineage(store, w)

    @router.post('/workspaces/{w}/ingest/rows')
    def ingest_rows(w: str, spec: RowsSpec):
        return ingestion.ingest(w, **spec.model_dump())

    @router.post('/workspaces/{w}/ingest/file')
    async def ingest_file(w: str, request: Request, file: UploadFile = File(...), name: str | None = Form(None),
                          dataset_id: str | None = Form(None), mode: str | None = Form(None),
                          primary_key: str | None = Form(None)):
        workspace(w)
        def option(key, form_value):
            query_value = request.query_params.get(key)
            if form_value is not None and query_value is not None and form_value != query_value:
                raise ValueError(f'Conflicting form and query values for {key}')
            return form_value if form_value is not None else query_value

        dataset_id = option('dataset_id', dataset_id)
        mode = option('mode', mode) or 'replace'
        if mode not in ('replace', 'append', 'upsert'):
            raise ValueError('Upload mode must be replace, append or upsert')
        primary_key = option('primary_key', primary_key)
        name = option('name', name)
        label = None if dataset_id and not name else Path((name or file.filename or 'Dataset').replace('\\', '/')).name
        if label is not None and (not label.strip() or len(label) > 200):
            raise ValueError('Dataset name must be 1 to 200 characters')
        data = await file.read(MAX_BYTES + 1)
        try:
            rows = parse_file(file.filename, data)
        except ValueError:
            raise
        except Exception:
            raise ValueError('File parsing failed; verify the format and file contents') from None
        # A raw union can contain duplicate business IDs across otherwise unique files.
        # Only an explicitly supplied or existing primary key constrains file appends.
        return ingestion.ingest(w, label, rows, primary_key=primary_key, mode=mode, dataset_id=dataset_id,
                                infer_primary_key=mode != 'append')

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
    def sync(w: str, s: str, sync: bool = False):
        source = store.get('source', s, w)
        if sync:
            return sync_source(w, source)
        job = {'id': uid(), 'workspace_id': w, 'source_id': s, 'kind': 'source_sync',
               'status': 'queued', 'queued_at': now(), 'started_at': None, 'finished_at': None}
        def perform_sync():
            return {'dataset_id': sync_source(w, source)['id']}
        app.state.jobs.submit('job', w, job, perform_sync)
        return JSONResponse({**job, 'job_id': job['id']}, status_code=202)

    @router.get('/workspaces/{w}/jobs/{ident}')
    def job_status(w: str, ident: str):
        return store.get('job', ident, w)

    def sync_source(w, source):
        try:
            return ingestion.sync(w, source)
        except Exception as exc:
            with store.lock:
                current = store.get('source', source['id'], w)
                store.put('source', {**current, 'last_error': str(exc)[:1000]}, w)
            if isinstance(exc, (ValueError, KeyError)):
                raise
            raise ValueError('Source sync failed; verify data format and source configuration') from None

    @router.post('/workspaces/{w}/sources/{s}/webhook')
    async def webhook(w: str, s: str, request: Request):
        source = store.get('source', s, w)
        if source['kind'] != 'webhook':
            raise ValueError('Source is not a webhook')
        stamp = time.monotonic()
        window = webhook_windows.setdefault((w, s), deque())
        while window and stamp - window[0] >= 60:
            window.popleft()
        if len(window) >= 60:
            raise HTTPException(429, 'Webhook rate limit exceeded', headers={'Retry-After': '60'})
        window.append(stamp)
        expected = env_value(source['config']['secret_env'])
        if not hmac.compare_digest(request.headers.get('x-webhook-secret', '').encode(), expected.encode()):
            return JSONResponse({'detail': 'Valid webhook secret required'}, status_code=401)
        body_bytes = bytearray()
        async for chunk in request.stream():
            if len(body_bytes) + len(chunk) > MAX_BYTES:
                raise HTTPException(413, 'Webhook payload exceeds the upload limit')
            body_bytes.extend(chunk)
        try:
            body = json.loads(body_bytes)
        except (ValueError, UnicodeError):
            raise HTTPException(400, 'Expected a JSON payload') from None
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

    @router.get('/workspaces/{w}/objects/{type_id}/{record_id}')
    def object_detail(w: str, type_id: str, record_id: str):
        typ = store.get('type', type_id, w)
        for row in ontology.objects(w, type_id):
            if str(row[typ['primary_key']]) == record_id:
                return row
        raise KeyError('object not found')

    @router.get('/workspaces/{w}/objects/{type_id}/{record_id}/links')
    def links(w: str, type_id: str, record_id: str):
        return ontology.links(w, type_id, record_id)

    @router.post('/workspaces/{w}/actions/{action_id}/execute')
    def action_execute(w: str, action_id: str, spec: ActionRequest):
        action = store.get('action', action_id, w)
        record = action_record(w, action, spec)
        if action.get('execution_mode', 'draft_review') == 'draft_review' or spec.draft_only:
            from .reviews import request_action
            return request_action(store, w, action, spec, record)
        return apply_action(w, action, spec, record)

    def action_record(w, action, spec):
        typ = store.get('type', action['object_type_id'], w)
        record = next((r for r in ontology.objects(w, typ['id']) if str(r[typ['primary_key']]) == spec.record_id), None)
        if record is None:
            raise KeyError('object not found')
        if action['kind'] == 'update' and not set(spec.parameters) <= set(action['config']['allowed_properties']):
            raise ValueError('Action parameters include properties not allowed by this action')
        return record

    def apply_action(w, action, spec, record):
        action_id = action['id']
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

    def apply_reviewed_action(w, item):
        with store.lock:
            action = store.get('action', item['_action']['id'], w)
            spec = ActionRequest.model_validate(item['_request'])
            record = action_record(w, action, spec)
            if action != item['_action'] or record != item['_record']:
                raise ValueError('Action or record changed since draft creation. Generate a new draft.')
            if action['kind'] == 'workflow':
                flow = store.get('workflow', action['config']['workflow_id'], w)
                if flow['version'] != item['_workflow_version']:
                    raise ValueError('Target workflow changed since draft creation. Generate a new draft.')
            return apply_action(w, action, spec, record)

    @router.get('/workspaces/{w}/workflows')
    def list_workflows(w: str):
        workspace(w)
        return store.list('workflow', w)

    @router.get('/workspaces/{w}/workflows/{ident}/export')
    def workflow_export(w: str, ident: str, format: Literal["python", "yaml", "json"] = "json"):
        from .export import export_workflow
        workspace(w)
        return export_workflow(store, w, ident, format)

    def save_workflow(w, spec, ident=None):
        data = spec.model_dump()
        workflows.validate(w, data)
        with store.lock:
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
    def workflow_run(w: str, ident: str, sync: bool = False, draft_only: bool = False):
        flow = store.get('workflow', ident, w)
        return execute_or_queue(w, flow, sync=sync, draft_only=draft_only)

    def submit_run(w, flow, replay=None, fresh=False, draft_only=False):
        flow = effective_flow(flow, draft_only)
        record = workflows.prepare(w, flow, replay, fresh)
        def execute():
            return workflows.run(w, flow, replay=replay, fresh=fresh, prepared=record)
        app.state.jobs.submit('run', w, record, execute)
        return {**public_run(record), 'run_id': record['id']}

    def effective_flow(flow, draft_only):
        if not draft_only:
            return flow
        return {**flow, '_force_draft_only': True, 'nodes': [
            {**n, 'execution_mode': 'draft_review'} if n['type'] == 'write_ontology' or
            (n['type'] == 'http' and n['config']['method'] != 'GET') else n for n in flow['nodes']
        ]}

    def execute_or_queue(w, flow, sync=False, replay=None, fresh=False, draft_only=False):
        if sync:
            record = workflows.run(w, effective_flow(flow, draft_only), replay=replay, fresh=fresh)
            return workflows.detail(record, full=True)
        return JSONResponse(submit_run(w, flow, replay, fresh, draft_only), status_code=202)

    app.state.submit_run = submit_run

    @router.get('/workspaces/{w}/runs')
    def runs(w: str):
        workspace(w)
        return [{k: v for k, v in public_run(r).items() if k != 'steps'} | {'step_count': len(r['steps'])} for r in reversed(store.list('run', w))]

    @router.get('/workspaces/{w}/runs/{ident}')
    def run_detail(w: str, ident: str):
        return workflows.detail(store.get('run', ident, w))

    @router.get('/workspaces/{w}/runs/{ident}/steps/{node_id}')
    def step_rows(w: str, ident: str, node_id: str, side: str = 'output', offset: int = 0, limit: int = 100):
        if side not in ('input', 'output', 'ai_calls', 'diff') or offset < 0 or not 1 <= limit <= 1000:
            raise ValueError('Choose an input, output, diff or ai_calls page, a nonnegative offset and a limit of 1..1000')
        record = store.get('run', ident, w)
        step = next((s for s in record['steps'] if s['node_id'] == node_id), None)
        if step is None:
            raise KeyError('Run step not found')
        rows, total = workflows.page(w, step, side, offset, limit)
        return {'rows': rows, 'total': total, 'offset': offset, 'limit': limit}

    @router.post('/workspaces/{w}/runs/{ident}/cancel')
    def cancel_run(w: str, ident: str):
        result = app.state.jobs.cancel(w, ident)
        return {'id': ident, 'run_id': ident, 'status': result['status']}

    @router.post('/workspaces/{w}/runs/{ident}/replay')
    def replay(w: str, ident: str, spec: ReplayRequest, sync: bool = False):
        old = store.get('run', ident, w)
        if old['status'] in ('queued', 'running'):
            raise ValueError('Finish or cancel the original run before replaying it')
        return execute_or_queue(w, old['_workflow'], sync=sync, replay=old, fresh=spec.fresh)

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

    @router.get('/workspaces/{w}/settings/ai')
    def workspace_settings(w: str):
        workspace(w)
        return ai.public_settings(w)

    @router.put('/workspaces/{w}/settings/ai')
    def workspace_settings_update(w: str, spec: AISettings):
        workspace(w)
        return ai.save(spec.model_dump(), w)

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

    from .deletion import add_delete_routes
    add_delete_routes(router, store)
    from .agency import agency_router
    router.include_router(agency_router(store, workflows, apply_reviewed_action))
    app.include_router(reference_router(store))
    app.include_router(router)
    for extension in extra_routers or ():
        app.include_router(extension)
    from .mcp_server import install_mcp
    install_mcp(app, store)
    if auth_middleware is not None:
        app.add_middleware(auth_middleware)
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
