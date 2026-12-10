"""Versioned, data-free workspace definitions. External connections require rebinding."""
import copy
import re
from .models import ActionTypeSpec, LinkTypeSpec, ObjectTypeSpec, ViewSpec, WorkflowSpec
from .storage import now, uid


UNBOUND_URL = 'https://unconfigured.invalid/'
UNBOUND_PROMPT = '[Configure a prompt for this workspace]'
KINDS = {'datasets': 'dataset', 'object_types': 'type', 'link_types': 'link',
         'workflows': 'workflow', 'actions': 'action', 'views': 'view'}
MODELS = {'type': ObjectTypeSpec, 'link': LinkTypeSpec, 'workflow': WorkflowSpec,
          'action': ActionTypeSpec, 'view': ViewSpec}
REFERENCES = {'object_type_id': 'type', 'context_type_id': 'type', 'source_type_id': 'type',
              'target_type_id': 'type', 'dataset_id': 'dataset', 'workflow_id': 'workflow'}
SENSITIVE = re.compile(r'password|secret|token|api.?key|credential|authorization|private.?key', re.I)


def allowed_fields(item, keys):
    return {key: copy.deepcopy(item[key]) for key in keys if key in item}


def filter_config(cfg):
    rule = allowed_fields(cfg, ('column', 'operator', 'value'))
    if isinstance(rule.get('value'), (str, list, dict)) or SENSITIVE.search(str(rule.get('column', ''))):
        rule['value'] = '[Configure filter value]'
    return rule


def scrub_schema(spec):
    """Discard annotations while preserving actual property names and constraints."""
    if not isinstance(spec, dict):
        return copy.deepcopy(spec)
    out = {}
    for key, value in spec.items():
        if key in ('examples', 'default', 'description', '$comment', 'example') or key.startswith('x-'):
            continue
        if key in ('properties', 'patternProperties', '$defs', 'definitions', 'dependentSchemas'):
            out[key] = {}
            for name, child in value.items():
                cleaned = scrub_schema(child)
                if SENSITIVE.search(name) and isinstance(cleaned, dict):
                    cleaned = allowed_fields(cleaned, ('type',))
                out[key][name] = cleaned
        elif key in ('oneOf', 'anyOf', 'allOf', 'prefixItems'):
            out[key] = [scrub_schema(child) for child in value]
        elif key in ('items', 'additionalProperties', 'unevaluatedProperties', 'not', 'if', 'then', 'else', 'contains'):
            out[key] = scrub_schema(value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def definition(kind, item):
    if kind == 'dataset':
        return {'name': item['name'], 'primary_key': item.get('primary_key'),
                'schema': [allowed_fields(c, ('name', 'type', 'nullable', 'primary_key')) for c in item['schema']]}
    data = MODELS[kind].model_validate(allowed_fields(item, MODELS[kind].model_fields)).model_dump()
    if kind == 'workflow':
        for node in data['nodes']:
            cfg = node['config']
            if node['type'] == 'http':
                cfg['url'] = UNBOUND_URL
            elif node['type'].startswith('ai_'):
                cfg['prompt'] = UNBOUND_PROMPT
                if 'output_schema' in cfg:
                    cfg['output_schema'] = scrub_schema(cfg['output_schema'])
            elif node['type'] == 'filter':
                node['config'] = filter_config(cfg)
    elif kind == 'action':
        cfg = data['config']
        if data['kind'] == 'webhook':
            data['config'] = {'url': UNBOUND_URL}
        else:
            data['config'] = allowed_fields(cfg, ('allowed_properties',) if data['kind'] == 'update' else ('workflow_id',))
    elif kind == 'view':
        cfg = data['config']
        data['config'] = allowed_fields(cfg, ('group_by', 'review_column'))
        data['config']['filters'] = [filter_config(f) for f in cfg.get('filters', [])]
    return data


def remap(kind, data, ids):
    # Only replace known foreign-key fields; schema property names and user
    # column mappings may legitimately contain identical strings.
    def fields(obj):
        for key, target_kind in REFERENCES.items():
            if key in obj and obj[key] is not None:
                try:
                    obj[key] = ids[target_kind][obj[key]]
                except (KeyError, TypeError):
                    raise ValueError(f'Template references an unknown {key}') from None
    fields(data)
    if kind == 'workflow':
        for trigger in data.get('triggers', []):
            fields(trigger)
        for node in data['nodes']:
            fields(node['config'])
    if kind == 'action':
        fields(data['config'])
    return data


def export_template(store, w):
    store.get('workspace', w)
    with store.lock:
        collections = {k: store.list(kind, w) for k, kind in KINDS.items()}
        ids = {kind: {item['id']: f'{kind}-{i+1}' for i, item in enumerate(collections[k])}
               for k, kind in KINDS.items()}
        result = {'version': 1}
        for key, kind in KINDS.items():
            result[key] = [{'id': ids[kind][item['id']], **remap(kind, definition(kind, item), ids)}
                           for item in collections[key]]
        return result


def import_template(store, workflows, name, template):
    if template.get('version') != 1 or set(template) - {'version', *KINDS}:
        raise ValueError('Unsupported workspace template format')
    ids, prepared = {}, {}
    for key, kind in KINDS.items():
        items = template.get(key)
        if not isinstance(items, list) or len(items) > 1000:
            raise ValueError(f'Template {key} must contain at most 1000 definitions')
        ids[kind] = {}
        for item in items:
            ident = item.get('id') if isinstance(item, dict) else None
            if not isinstance(ident, str) or not ident or ident in ids[kind]:
                raise ValueError(f'Template {key} contains invalid or duplicate IDs')
            ids[kind][ident] = uid()
    for key, kind in KINDS.items():
        prepared[kind] = []
        for item in template[key]:
            try:
                spec = remap(kind, definition(kind, item), ids)
            except (KeyError, TypeError, AttributeError):
                raise ValueError(f'Malformed {kind} definition') from None
            prepared[kind].append({'id': ids[kind][item['id']], **spec})
    workspace = {'id': uid(), 'name': name, 'created_at': now()}
    w, stamp = workspace['id'], workspace['created_at']
    with store.lock:
        try:
            for dataset in prepared['dataset']:
                columns = dataset['schema']
                names = [c['name'] for c in columns]
                if len(set(names)) != len(names) or '_lineage' in names or any(not isinstance(n, str) or not n or len(n) > 200 for n in names):
                    raise ValueError('Invalid template dataset schema')
                if dataset['primary_key'] and dataset['primary_key'] not in names:
                    raise ValueError('Template primary key must name a declared column')
                rev = uid()
                diff = {'added': columns, 'removed': [], 'changed': []}
                store.write_revision(rev, [])
                store.put('revision', {'id': rev, 'dataset_id': dataset['id'], 'row_count': 0, 'schema': columns,
                                       'schema_diff': diff, 'created_at': stamp, 'parent_revision_id': None}, w)
                store.put('dataset', {**dataset, 'workspace_id': w, 'revision_id': rev, 'row_count': 0,
                                      'schema_diff': diff, 'created_at': stamp, 'updated_at': stamp}, w)
            for kind in ('type', 'link', 'workflow', 'action', 'view'):
                for item in prepared[kind]:
                    if kind in ('type', 'workflow'):
                        if kind == 'type':
                            workflows.ontology.validate_type(w, item)
                        else:
                            workflows.validate(w, item, check_network=False)
                        item.update(workspace_id=w, version=1, created_at=stamp, updated_at=stamp)
                        store.put(kind + '_version', {**item, 'id': item['id'] + ':1', kind + '_id': item['id']}, w)
                    if kind == 'link':
                        for side in ('source', 'target'):
                            typ = store.get('type', item[side + '_type_id'], w)
                            if item[side + '_property'] not in {p['name'] for p in typ['properties']}:
                                raise ValueError('Template link references an unknown property')
                    store.put(kind, item, w)
            store.audit(w, 'template_imported')
            return store.put('workspace', workspace)
        except Exception:
            store.delete_workspace(w)
            raise
