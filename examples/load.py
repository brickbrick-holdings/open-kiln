"""Load a fictional example into a new workspace via the public Open Kiln API."""
import argparse
import json
import os
from pathlib import Path

import httpx


EXAMPLES = Path(__file__).resolve().parent
PROJECTS = ('agency-ops-seed', 'supply-chain-bronze-silver', 'invoice-po-reconciliation')


def load_example(client, project):
    folder = EXAMPLES / project
    manifest = json.loads((folder / 'workspace.json').read_text(encoding='utf-8'))

    def request(method, path, **kwargs):
        response = client.request(method, '/api/v1' + path, **kwargs)
        if response.is_error:
            raise RuntimeError(f'{method} {path} returned {response.status_code}: {response.text}')
        return response.json()

    workspace = request('POST', '/workspaces', json={'name': manifest['name']})
    base = '/workspaces/' + workspace['id']
    print(f'Created {workspace["name"]} ({workspace["id"]})', flush=True)
    if project == 'agency-ops-seed':
        request('POST', base + '/seed')
        return workspace

    datasets, types = {}, {}
    for source in manifest['datasets']:
        filename = source['file']
        form = {'name': source['name'], 'mode': 'append'}
        if source.get('primary_key'):
            form['primary_key'] = source['primary_key']
        with (folder / filename).open('rb') as stream:
            dataset = request('POST', base + '/ingest/file', data=form, files={'file': (filename, stream, 'text/csv')})
        datasets[dataset['name']] = dataset['id']

    def save_workflow(filename):
        spec = json.loads((folder / filename).read_text(encoding='utf-8'))
        spec['dataset_id'] = datasets[spec['dataset_id']]
        for node in spec['nodes']:
            config = node['config']
            if node['type'] == 'join':
                config['dataset_id'] = datasets[config['dataset_id']]
            if node['type'] == 'write_ontology':
                config['object_type_id'] = types[config['object_type_id']]
        return request('POST', base + '/workflows', json=spec)

    preparation = save_workflow(manifest['prepare'])
    run = request('POST', base + '/workflows/' + preparation['id'] + '/run?sync=true')
    if run['status'] != 'completed':
        raise RuntimeError(f'Preparation run {run["id"]} {run["status"]}: {run.get("error")}')
    for dataset in request('GET', base + '/datasets'):
        datasets[dataset['name']] = dataset['id']
    for spec in manifest['object_types']:
        properties = [{'name': name, 'source_column': name, 'type': typ} for name, typ in spec['properties'].items()]
        obj = request('POST', base + '/ontology/types', json={
            **spec, 'dataset_id': datasets[spec['dataset_id']], 'properties': properties,
        })
        types[obj['name']] = obj['id']
    for link in manifest['links']:
        request('POST', base + '/ontology/links', json={
            **link, 'source_type_id': types[link['source_type_id']], 'target_type_id': types[link['target_type_id']],
        })
    for spec in manifest.get('actions', []):
        request('POST', base + '/ontology/actions', json={**spec, 'object_type_id': types[spec['object_type_id']]})
    for spec in manifest['views']:
        request('POST', base + '/views', json={**spec, 'object_type_id': types[spec['object_type_id']]})
    for filename in manifest.get('workflows', []):
        save_workflow(filename)
    return workspace


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project', choices=PROJECTS)
    parser.add_argument('--base-url', default='http://127.0.0.1:8000', help='Engine origin (default: %(default)s)')
    args = parser.parse_args()
    token = os.getenv('OPEN_KILN_TOKEN')
    headers = {'Authorization': 'Bearer ' + token} if token else {}
    with httpx.Client(base_url=args.base_url, headers=headers, timeout=60) as client:
        load_example(client, args.project)
    print('Select the new workspace in the workbench.')


if __name__ == '__main__':
    main()
