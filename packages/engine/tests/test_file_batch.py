from fastapi.testclient import TestClient

from open_kiln.app import create_app


def new_workspace(client):
    response = client.post('/api/v1/workspaces', json={'name': 'Imports'})
    response.raise_for_status()
    return '/api/v1/workspaces/' + response.json()['id']


def upload(client, base, filename, content, *, form=None, query=None):
    return client.post(base + '/ingest/file', files={'file': (filename, content)}, data=form, params=query)


def test_combine_retains_duplicates_unions_columns_and_survives_bad_file(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        base = new_workspace(client)
        first = upload(client, base, 'a.csv', 'id,name\n1,West\n', form={'mode': 'append', 'name': 'Bronze'})
        first.raise_for_status()
        item = first.json()
        assert item['name'] == 'Bronze' and item['primary_key'] is None
        target = {'dataset_id': item['id'], 'mode': 'append'}
        invalid = upload(client, base, 'bad.json', '{', form=target)
        assert invalid.status_code == 400
        second = upload(client, base, 'b.csv', 'id,region\n1,EU\n,US\n', query=target)
        second.raise_for_status()
        assert second.json()['id'] == item['id']
        assert second.json()['name'] == 'Bronze'
        assert {col['name'] for col in second.json()['schema']} >= {'id', 'name', 'region'}
        endpoint = base + '/datasets/' + item['id']
        rows = client.get(endpoint).json()['rows']
        assert [row['id'] for row in rows] == [1, 1, None]
        assert [row['_lineage'][-1]['revision_id'] for row in rows] == [
            item['revision_id'], second.json()['revision_id'], second.json()['revision_id']
        ]
        assert len(client.get(endpoint + '/revisions').json()) == 2
        foreign = new_workspace(client)
        assert upload(client, foreign, 'b.csv', 'id\n2\n', form=target).status_code == 404


def test_file_upsert_replace_and_legacy_separate_upload(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        base = new_workspace(client)
        initial = upload(client, base, 'prices.csv', 'id,usd\na,10\nb,20\n')
        initial.raise_for_status()
        dataset = initial.json()
        assert dataset['primary_key'] == 'id'
        separate = upload(client, base, 'prices.csv', 'id,usd\na,12\n')
        assert separate.json()['id'] != dataset['id']
        update = {'mode': 'upsert', 'dataset_id': dataset['id']}
        response = upload(client, base, 'changes.csv', 'id,usd\nb,22\nc,30\n', form=update)
        response.raise_for_status()
        assert response.json()['name'] == 'prices.csv'
        assert response.json()['row_count'] == 3
        endpoint = base + '/datasets/' + dataset['id']
        assert [(r['id'], r['usd']) for r in client.get(endpoint).json()['rows']] == [
            ('a', 10), ('b', 22), ('c', 30)
        ]
        duplicate = upload(client, base, 'dupe.csv', 'id\na\n', form=dict(update, mode='append'))
        assert duplicate.status_code == 400
        assert client.get(endpoint).json()['total'] == 3
        replaced = upload(client, base, 'replace.csv', 'id,usd\na,5\n', query=dict(update, mode='replace'))
        assert replaced.json()['row_count'] == 1 and replaced.json()['name'] == 'prices.csv'
        assert upload(client, base, 'x.csv', 'label\na\n', form={'mode': 'invalid'}).status_code == 400
        assert upload(client, base, 'x.csv', 'label\na\n', form={'mode': 'upsert'}).status_code == 400
        keyed = upload(client, base, 'x.csv', 'label\na\n', form={'mode': 'upsert', 'primary_key': 'label'})
        assert keyed.json()['primary_key'] == 'label'
