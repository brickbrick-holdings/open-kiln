"""Map a conservative JSON Schema subset to the strict OpenAI wire format."""
from copy import deepcopy
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.exceptions import Unresolvable
from referencing.jsonschema import DRAFT202012


def output_validator(schema):
    """Compile a self-contained output schema before accepting a workflow or calling a provider."""
    Draft202012Validator.check_schema(schema)
    registry = Registry()
    root = DRAFT202012.create_resource(schema)
    pending = [(root, registry.resolver_with_root(root))]
    seen = set()
    while pending:
        resource, resolver = pending.pop()
        node = resource.contents
        if isinstance(node, bool) or id(node) in seen:
            continue
        seen.add(id(node))
        for keyword in ('$ref', '$dynamicRef', '$recursiveRef'):
            if keyword in node:
                try:
                    resolved = resolver.lookup(node[keyword])
                except Unresolvable:
                    raise ValueError('AI schema references must resolve within the supplied schema') from None
                if not isinstance(resolved.contents, (dict, bool)):
                    raise ValueError('AI schema reference must identify a schema')
                target = Resource.from_contents(resolved.contents, default_specification=DRAFT202012)
                pending.append((target, resolved.resolver))
        for child in resource.subresources():
            pending.append((child, resolver.in_subresource(child)))
    return Draft202012Validator(schema, registry=registry)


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


def omit_optional_nulls(value, schema, validator):
    """Restore absent optional properties encoded as null for strict wire validation."""
    if '$ref' in schema:
        key = schema['$ref'].removeprefix('#/$defs/')
        schema = validator.schema.get('$defs', {}).get(key, schema)
    if isinstance(value, dict):
        props = schema.get('properties', {})
        result = {}
        for key, item in value.items():
            field = props.get(key, {})
            if item is None and key not in schema.get('required', []) and not validator.evolve(schema=field).is_valid(None):
                continue
            result[key] = omit_optional_nulls(item, field, validator)
        return result
    if isinstance(value, list):
        return [omit_optional_nulls(item, schema.get('items', {}), validator) for item in value]
    return value
