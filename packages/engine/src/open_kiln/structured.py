"""Map a conservative JSON Schema subset to the strict OpenAI wire format."""
from copy import deepcopy


def openai_schema(schema):
    allowed = {'type', 'properties', 'required', 'additionalProperties', 'items', 'anyOf',
               'enum', '$defs', '$ref', 'description', 'title', 'default'}
    def normalize(node):
        if not isinstance(node, dict) or node.keys() - allowed:
            raise ValueError
        node.pop('default', None)
        if '$ref' in node and not node['$ref'].startswith('#/$defs/'):
            raise ValueError
        for value in node.get('$defs', {}).values():
            normalize(value)
        for value in node.get('anyOf', []):
            normalize(value)
        if 'items' in node:
            normalize(node['items'])
        typ = node.get('type')
        if 'properties' in node or typ == 'object' or isinstance(typ, list) and 'object' in typ:
            props = node.get('properties')
            if not isinstance(props, dict) or node.get('additionalProperties', False) is not False:
                raise ValueError
            for name, field in props.items():
                normalize(field)
                if name not in node.get('required', []):
                    if isinstance(field.get('type'), str) and 'enum' not in field:
                        field['type'] = list(dict.fromkeys([field['type'], 'null']))
                    else:
                        props[name] = {'anyOf': [field, {'type': 'null'}]}
            node.update(additionalProperties=False, required=list(props))
    wire = deepcopy(schema)
    try:
        normalize(wire)
    except ValueError:
        return False, schema
    return True, wire


def omit_optional_nulls(value, schema, root):
    """Restore absent optional properties encoded as null for strict wire validation."""
    from jsonschema import Draft202012Validator
    if '$ref' in schema:
        key = schema['$ref'].removeprefix('#/$defs/')
        schema = root.get('$defs', {}).get(key, schema)
    if isinstance(value, dict):
        props = schema.get('properties', {})
        result = {}
        for key, item in value.items():
            field = props.get(key, {})
            if item is None and key not in schema.get('required', []) and not Draft202012Validator(root).evolve(schema=field).is_valid(None):
                continue
            result[key] = omit_optional_nulls(item, field, root)
        return result
    if isinstance(value, list):
        return [omit_optional_nulls(item, schema.get('items', {}), root) for item in value]
    return value
