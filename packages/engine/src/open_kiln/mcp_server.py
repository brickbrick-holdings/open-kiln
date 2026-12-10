"""Workspace-scoped MCP tools over the same authorized API used by the workbench."""
import argparse
import json
import os
import re
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import quote, urlsplit
from typing import Annotated, Any

import anyio
import httpx
import httpx2
from mcp import Client, types
from mcp.client.streamable_http import streamable_http_client
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from . import __version__
from .execution_context import mcp_workspace_context

Identifier = Annotated[str, Field(pattern=r'^[A-Za-z0-9_-]{1,128}$')]
PageSize = Annotated[int, Field(ge=1, le=100)]
RESULT_BYTES = 512 * 1024


class Arguments(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)


class Page(Arguments):
    limit: PageSize = 50
    offset: int = Field(default=0, ge=0)


class Query(Arguments):
    type_id: Identifier
    query: str = Field(default='', max_length=512)
    limit: PageSize = 25


class ObjectKey(Arguments):
    type_id: Identifier
    record_id: str = Field(min_length=1, max_length=512)


class Dataset(Arguments):
    dataset_id: Identifier


class Workflow(Arguments):
    workflow_id: Identifier


class Run(Arguments):
    run_id: Identifier


class Reviews(Page):
    view_id: Identifier | None = None


class Action(Arguments):
    action_id: Identifier
    record_id: str = Field(min_length=1, max_length=512)
    parameters: dict[str, Any] = Field(default_factory=dict, max_length=100)


def fields(record, *names):
    return {key: record[key] for key in names if key in record}


def page(items, args):
    return {'items': items[args.offset:args.offset + args.limit], 'total': len(items)}


class WorkspaceAPI:
    def __init__(self, client, workspace):
        self.client = client
        self.prefix = '/api/v1/workspaces/' + workspace

    async def fetch(self, path, method='GET', **options):
        response = await self.client.request(method, self.prefix + path, **options)
        if response.is_error:
            raise ValueError(f'Workspace API rejected this request (HTTP {response.status_code}).')
        return response.json()

    async def list_object_types(self, args):
        definitions = await self.fetch('/ontology')
        return page(definitions['object_types'], args)

    async def query_objects(self, args):
        return await self.fetch('/objects/' + args.type_id, params={'q': args.query, 'limit': args.limit})

    async def get_object_with_links(self, args):
        if (args.record_id in ('.', '..') or any(c in args.record_id for c in '/\\')
                or re.search(r'%(?:2e|2f|5c|25)', args.record_id, re.IGNORECASE)):
            raise ValueError('This record ID cannot be addressed as a URL segment.')
        path = f'/objects/{args.type_id}/{quote(args.record_id, safe="")}'
        record = await self.fetch(path)
        links = await self.fetch(path + '/links')
        return {'object': record, 'links': [
            {'name': link['link_type']['name'], 'type_id': link['object_type']['id'],
             'rows': link['rows'][:25], 'total': len(link['rows'])} for link in links[:25]
        ], 'total_link_types': len(links)}

    async def list_datasets(self, args):
        items = await self.fetch('/datasets')
        return page([fields(x, 'id', 'name', 'row_count', 'revision_id', 'updated_at') for x in items], args)

    async def preview_dataset_schema(self, args):
        data = await self.fetch('/datasets/' + args.dataset_id, params={'limit': 1})
        return fields(data['dataset'], 'id', 'name', 'schema', 'schema_diff', 'primary_key', 'revision_id', 'row_count')

    async def list_workflows(self, args):
        items = await self.fetch('/workflows')
        return page([fields(x, 'id', 'name', 'dataset_id', 'version', 'updated_at') for x in items], args)

    async def run_workflow(self, args):
        job = await self.fetch(f'/workflows/{args.workflow_id}/run', 'POST', params={'draft_only': 'true'})
        return fields(job, 'id', 'run_id', 'workflow_id', 'status')

    async def get_run_status(self, args):
        run = await self.fetch('/runs/' + args.run_id)
        return fields(run, 'id', 'run_id', 'workflow_id', 'trigger_source', 'status', 'started_at', 'finished_at', 'step_count')

    async def list_review_queue(self, args):
        if args.view_id:
            views = await self.fetch('/views')
            if not any(v['id'] == args.view_id and v['kind'] == 'review' for v in views):
                raise ValueError('Select a review view from this workspace.')
            data = await self.fetch(f'/views/{args.view_id}/rows')
            return page(data['rows'], args)
        items = await self.fetch('/reviews', params={'status': 'pending'})
        return page([fields(x, 'id', 'kind', 'status', 'name', 'label', 'action_id', 'record_id',
                            'workflow_id', 'run_id', 'node_id', 'created_at') for x in items], args)

    async def execute_action(self, args):
        receipt = await self.fetch(f'/actions/{args.action_id}/execute', 'POST',
                                   json={'record_id': args.record_id, 'parameters': args.parameters, 'draft_only': True})
        return fields(receipt, 'id', 'review_id', 'status')


TOOLS = {
    'list_object_types': (Page, 'List mapped object types and properties.'),
    'query_objects': (Query, 'Search this workspace’s typed objects. Returns at most 100 records.'),
    'get_object_with_links': (ObjectKey, 'Read one typed record with up to 25 links and 25 records per link.'),
    'list_datasets': (Page, 'List dataset IDs, versions and record counts.'),
    'preview_dataset_schema': (Dataset, 'Inspect the current columns, primary key and schema changes.'),
    'list_workflows': (Page, 'List saved workflows available for execution.'),
    'run_workflow': (Workflow, 'Queue a saved workflow. External writes require human review.'),
    'get_run_status': (Run, 'Read a queued workflow’s execution status.'),
    'list_review_queue': (Reviews, 'List pending drafts or specify a saved review view ID to read flagged objects.'),
    'execute_action': (Action, 'Submit one action on a record as a draft for human review.'),
}
RESOURCE_TO_TOOL = {'kiln://workspace/ontology': 'list_object_types',
                    'kiln://workspace/datasets': 'list_datasets',
                    'kiln://workspace/workflows': 'list_workflows',
                    'kiln://workspace/review': 'list_review_queue'}
SCHEMAS = {name: model.model_json_schema() for name, (model, _) in TOOLS.items()}


def tool_result(data, error=False):
    payload = json.dumps(data, ensure_ascii=False)
    if len(payload.encode()) > RESULT_BYTES:
        return tool_result({'error': 'Result exceeds 512 KiB. Narrow the query or reduce the page size.'}, True)
    return types.CallToolResult(content=[types.TextContent(type='text', text=payload)], is_error=error)


def make_server(on_call, on_read):
    async def list_tools(ctx, params):
        return types.ListToolsResult(tools=[
            types.Tool(name=name, description=desc, input_schema=SCHEMAS[name])
            for name, (_, desc) in TOOLS.items()
        ])

    async def list_resources(ctx, params):
        return types.ListResourcesResult(resources=[
            types.Resource(uri=uri, name=uri.rsplit('/', 1)[-1], mime_type='application/json')
            for uri in RESOURCE_TO_TOOL
        ])

    return Server('Open Kiln', version=__version__, get_tool_input_schema=SCHEMAS.get,
                  on_list_tools=list_tools, on_call_tool=on_call,
                  on_list_resources=list_resources, on_read_resource=on_read)


def workspace_id(request):
    values = request.query_params.getlist('workspace') + request.headers.getlist('x-open-kiln-workspace')
    if not values or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', values[0]) or len(set(values)) != 1:
        raise ValueError('Specify one workspace in the MCP URL or X-Open-Kiln-Workspace header.')
    return values[0]


def install_mcp(app, store):
    """Attach SDK routes and compose the SDK and engine lifespans."""
    async def perform(request, name, arguments):
        workspace = workspace_id(request)
        # In-process ASGI dispatch traverses the normal REST/tenant middleware.
        # Only fixed routes above can be selected, with no outbound HTTP transport.
        headers = {k: request.headers[k] for k in ('authorization', 'cookie', 'origin', 'x-api-key') if k in request.headers}
        peer = (request.client.host, request.client.port) if request.client else ('127.0.0.1', 0)
        transport = httpx.ASGITransport(app=app, client=peer)
        async with httpx.AsyncClient(transport=transport, base_url=str(request.base_url), headers=headers) as client:
            args = TOOLS[name][0].model_validate(arguments)
            scope_token = mcp_workspace_context.set(workspace)
            try:
                return await getattr(WorkspaceAPI(client, workspace), name)(args)
            finally:
                mcp_workspace_context.reset(scope_token)

    async def call_tool(ctx, params):
        if params.name not in TOOLS:
            return tool_result({'error': 'Unknown workspace tool.'}, True)
        try:
            return tool_result(await perform(ctx.request, params.name, params.arguments or {}))
        except ValidationError:
            return tool_result({'error': 'Arguments do not match the published tool schema.'}, True)
        except ValueError as exc:
            return tool_result({'error': str(exc)}, True)

    async def read_resource(ctx, params):
        uri = str(params.uri)
        if uri not in RESOURCE_TO_TOOL:
            raise ValueError('Unknown workspace resource.')
        data = await perform(ctx.request, RESOURCE_TO_TOOL[uri], {'limit': 25})
        result = tool_result(data)
        if result.is_error:
            raise ValueError('Resource exceeds preview size. Use the corresponding paginated tool.')
        return types.ReadResourceResult(contents=[
            types.TextResourceContents(uri=uri, mime_type='application/json', text=result.content[0].text)
        ])

    async def audit(ctx, call_next):
        if ctx.method != 'tools/call':
            return await call_next(ctx)
        name = (ctx.params or {}).get('name')
        name = name if isinstance(name, str) and name in TOOLS else 'unknown'
        workspace = workspace_id(ctx.request)
        receipt = await anyio.to_thread.run_sync(
            lambda: store.audit(workspace, 'mcp_tool', tool=name, status='started'))
        status = 'failed'
        try:
            result = await call_next(ctx)
            failed = result.get('isError', False) if isinstance(result, dict) else getattr(result, 'is_error', False)
            if not failed:
                status = 'completed'
            return result
        finally:
            with anyio.CancelScope(shield=True):
                await anyio.to_thread.run_sync(lambda: store.put('audit', {**receipt, 'status': status}, workspace))

    server = make_server(call_tool, read_resource)
    server.middleware.append(audit)
    hosts = ['localhost', '127.0.0.1', '[::1]'] + [
        h.strip() for h in os.getenv('OPEN_KILN_SERVER_HOSTS', '').split(',') if h.strip()]
    origins = [f'{scheme}://{host}' for scheme in ('http', 'https') for host in hosts]
    origins += [s + ':*' for s in origins]
    origins += [s.strip().rstrip('/') for s in os.getenv('OPEN_KILN_ALLOWED_ORIGINS', '').split(',') if s.strip()]
    transport = server.streamable_http_app(
        json_response=True, stateless_http=True, max_request_body_size=256 * 1024,
        transport_security=TransportSecuritySettings(allowed_hosts=hosts + [h + ':*' for h in hosts],
                                                    allowed_origins=origins))

    class ScopedEndpoint:
        async def __call__(self, scope, receive, send):
            request = Request(scope)
            try:
                workspace = workspace_id(request)
                await anyio.to_thread.run_sync(store.get, 'workspace', workspace)
            except (KeyError, ValueError) as exc:
                response = JSONResponse({'detail': str(exc)}, status_code=404 if isinstance(exc, KeyError) else 400)
                return await response(scope, receive, send)
            # Normalize optional trailing slash while preserving the query and credential context.
            return await transport({**scope, 'path': '/mcp', 'raw_path': b'/mcp'}, receive, send)

    endpoint = ScopedEndpoint()
    for path in ('/mcp', '/mcp/'):
        app.router.routes.append(Route(path, endpoint, methods=['GET', 'POST', 'DELETE']))
    previous_lifespan = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(application):
        async with previous_lifespan(application) as state, transport.router.lifespan_context(transport):
            yield state

    app.router.lifespan_context = lifespan


def desktop_connection():
    if sys.platform == 'win32':
        directory = Path(os.environ['APPDATA'])
    elif sys.platform == 'darwin':
        directory = Path.home() / 'Library/Application Support'
    else:
        directory = Path(os.getenv('XDG_DATA_HOME', Path.home() / '.local/share'))
    descriptor = directory / 'com.brickbrick.openkiln' / 'mcp-connection.json'
    try:
        info = json.loads(descriptor.read_text(encoding='utf-8'))
        base = urlsplit(info['base_url'])
        if (base.scheme != 'http' or base.hostname != '127.0.0.1' or not base.port or base.username
                or base.password or base.path not in ('', '/', '/api/v1') or base.query or base.fragment
                or not isinstance(info['token'], str) or not info['token']):
            raise ValueError('Invalid desktop connection.')
        return f'http://127.0.0.1:{base.port}/mcp', info['token']
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ValueError('Open the Open Kiln desktop application to connect to its engine.') from exc


async def serve_stdio(url, workspace, token):
    """Use the active engine so concurrent desktop and MCP writes share one store owner."""
    headers = {'X-Open-Kiln-Workspace': workspace}
    if token:
        headers['Authorization'] = 'Bearer ' + token
    async with httpx2.AsyncClient(headers=headers, timeout=60, trust_env=False) as client:
        async with Client(streamable_http_client(url, http_client=client)) as upstream:
            async def call_tool(ctx, params):
                return await upstream.call_tool(params.name, params.arguments)

            async def read_resource(ctx, params):
                return await upstream.read_resource(str(params.uri))

            server = make_server(call_tool, read_resource)
            async with stdio_server() as (reader, writer):
                await server.run(reader, writer, server.create_initialization_options())


def main():
    parser = argparse.ArgumentParser(description='Serve the selected Open Kiln workspace over MCP stdio.')
    parser.add_argument('--workspace', required=True)
    source = parser.add_mutually_exclusive_group()
    source.add_argument('--desktop', action='store_true', help='Use the running desktop engine')
    source.add_argument('--url', help='Running MCP HTTP endpoint (default http://127.0.0.1:8000/mcp)')
    args = parser.parse_args()
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', args.workspace):
        parser.error('Invalid workspace ID.')
    try:
        url, token = desktop_connection() if args.desktop else (
            args.url or 'http://127.0.0.1:8000/mcp', os.getenv('OPEN_KILN_TOKEN', ''))
        endpoint = urlsplit(url)
        if endpoint.username or endpoint.password or endpoint.fragment or endpoint.query or endpoint.scheme not in ('http', 'https'):
            raise ValueError('Use an HTTP(S) MCP endpoint without embedded credentials, queries or fragments.')
        if endpoint.scheme == 'http' and endpoint.hostname not in ('127.0.0.1', 'localhost', '::1'):
            raise ValueError('Remote MCP endpoints require HTTPS.')
    except ValueError as exc:
        parser.error(str(exc))
    anyio.run(serve_stdio, url, args.workspace, token)


if __name__ == '__main__':
    main()
