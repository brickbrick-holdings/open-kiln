"""Typed dataset projections, relationship traversal and audited mutations."""
from datetime import date
from difflib import SequenceMatcher
from .storage import now, uid, mutation


def cast(value, prop):
    if value is None:
        if prop.get('required'):
            raise ValueError(f'Required property {prop["name"]} is null')
        return None
    typ = prop['type']
    try:
        if typ == 'string':
            if isinstance(value, (dict, list)):
                raise ValueError()
            return str(value)
        if typ == 'integer':
            if isinstance(value, bool) or isinstance(value, float) and not value.is_integer():
                raise ValueError()
            return int(value)
        if typ == 'number':
            if isinstance(value, bool):
                raise ValueError()
            result = float(value)
            import math
            if not math.isfinite(result):
                raise ValueError()
            return result
        if typ == 'boolean':
            if value is True or value is False:
                return value
            if isinstance(value, str) and value.lower() in ('true', 'false'):
                return value.lower() == 'true'
            raise ValueError()
        return date.fromisoformat(str(value)).isoformat()
    except (ValueError, TypeError, OverflowError):
        raise ValueError(f'Property {prop["name"]} cannot be cast to {typ}') from None


class Ontology:
    def __init__(self, store, ingestion):
        self.store, self.ingestion = store, ingestion

    def validate_type(self, w, spec, type_id=None):
        data = self.store.get('dataset', spec['dataset_id'], w)
        names = [p['name'] for p in spec['properties']]
        cols = {p['name'] for p in data['schema']}
        if len(names) != len(set(names)) or '_lineage' in names:
            raise ValueError('Ontology property names must be distinct and cannot use _lineage')
        if spec['primary_key'] not in names:
            raise ValueError('Ontology primary_key must name a mapped property')
        if any(p['source_column'] not in cols for p in spec['properties']):
            raise ValueError('Every property must map an existing dataset column')
        self.project(spec, self.store.rows(data['revision_id']))
        if type_id:
            self.validate_dataset_revision(w, data['id'], self.store.rows(data['revision_id']), {type_id: {**spec, 'id': type_id}})

    @staticmethod
    def matches(left, right, link):
        if left is None or right is None:
            return False
        return left == right if link['match'] == 'exact' else SequenceMatcher(None, str(left).casefold(), str(right).casefold()).ratio() >= link.get('threshold', .85)

    def validate_link(self, link, source_rows, target_rows):
        if link['cardinality'] == 'M:N':
            return
        source_prop, target_prop = link['source_property'], link['target_property']
        if link['match'] == 'exact':
            from collections import Counter
            source_counts = Counter(str(r.get(source_prop)) for r in source_rows if r.get(source_prop) is not None)
            target_counts = Counter(str(r.get(target_prop)) for r in target_rows if r.get(target_prop) is not None)
            if any(source_counts[key] > 1 for key in source_counts.keys() & target_counts.keys()) or (link['cardinality'] == '1:1' and any(target_counts[key] > 1 for key in source_counts.keys() & target_counts.keys())):
                raise ValueError('Relationship matches violate declared cardinality')
            return
        # Fuzzy cardinality requires checking actual matched edge degrees.
        if len(source_rows) * len(target_rows) > 1000000:
            raise ValueError('Fuzzy cardinality validation exceeds one million candidate pairs; narrow the mapped dataset or use exact matching')
        target_degrees = [0] * len(target_rows)
        for source in source_rows:
            degree = 0
            for i, target in enumerate(target_rows):
                if self.matches(source.get(source_prop), target.get(target_prop), link):
                    degree += 1
                    target_degrees[i] += 1
                    if target_degrees[i] > 1 or (link['cardinality'] == '1:1' and degree > 1):
                        raise ValueError('Fuzzy relationship has ambiguous matches violating declared cardinality')

    def validate_dataset_revision(self, w, dataset_id, rows, type_overrides=None):
        types = {t['id']: t for t in self.store.list('type', w)}
        types.update(type_overrides or {})
        affected = {ident for ident, t in types.items() if t['dataset_id'] == dataset_id} | set(type_overrides or {})
        projected = {ident: self.project(types[ident], rows if types[ident]['dataset_id'] == dataset_id else self.store.rows(self.store.get('dataset', types[ident]['dataset_id'], w)['revision_id'])) for ident in affected}
        for link in self.store.list('link', w):
            if not affected.intersection((link['source_type_id'], link['target_type_id'])):
                continue
            for type_key, prop_key in (('source_type_id', 'source_property'), ('target_type_id', 'target_property')):
                ident = link[type_key]
                if link[prop_key] not in {p['name'] for p in types[ident]['properties']}:
                    raise ValueError('Type mapping would invalidate an existing relationship property')
                if ident not in projected:
                    projected[ident] = self.objects(w, ident)
            self.validate_link(link, projected[link['source_type_id']], projected[link['target_type_id']])

    def project(self, typ, rows):
        projected = [{**{p['name']: cast(row.get(p['source_column']), p) for p in typ['properties']}, '_lineage': row.get('_lineage', [])} for row in rows]
        keys = [r.get(typ['primary_key']) for r in projected]
        if any(k is None for k in keys) or len({str(k) for k in keys}) != len(keys):
            raise ValueError('Ontology primary key must be non-null and unique')
        return projected

    def objects(self, w, type_id):
        typ = self.store.get('type', type_id, w)
        data = self.store.get('dataset', typ['dataset_id'], w)
        return self.project(typ, self.store.rows(data['revision_id']))

    def links(self, w, type_id, record_id):
        typ = self.store.get('type', type_id, w)
        record = next((r for r in self.objects(w, type_id) if str(r[typ['primary_key']]) == record_id), None)
        if record is None:
            raise KeyError('object not found')
        result = []
        for link in self.store.list('link', w):
            if type_id not in (link['source_type_id'], link['target_type_id']):
                continue
            forward = type_id == link['source_type_id']
            target_id = link['target_type_id'] if forward else link['source_type_id']
            source_prop = link['source_property'] if forward else link['target_property']
            target_prop = link['target_property'] if forward else link['source_property']
            value = record.get(source_prop)
            def matches(row):
                other = row.get(target_prop)
                if value is None or other is None:
                    return False
                return self.matches(value, other, link)
            result.append({'link_type': link, 'object_type': self.store.get('type', target_id, w), 'rows': [r for r in self.objects(w, target_id) if matches(r)]})
        return result

    @mutation
    def update(self, w, action, record_id, parameters):
        typ = self.store.get('type', action['object_type_id'], w)
        if not set(parameters) <= set(action['config'].get('allowed_properties', [])):
            raise ValueError('Action parameters include properties not allowed by this action')
        props = {p['name']: p for p in typ['properties']}
        if not set(parameters) <= props.keys() or typ['primary_key'] in parameters:
            raise ValueError('Unknown properties or attempted primary-key mutation')
        primary_source = props[typ['primary_key']]['source_column']
        if any(props[name]['source_column'] == primary_source for name in parameters):
            raise ValueError('Action cannot mutate the primary-key source column through an alias')
        dataset = self.store.get('dataset', typ['dataset_id'], w)
        rows = self.store.rows(dataset['revision_id'])
        pk_prop = props[typ['primary_key']]
        pk = pk_prop['source_column']
        canonical = str(cast(record_id, pk_prop))
        row = next((r for r in rows if str(cast(r.get(pk), pk_prop)) == canonical), None)
        if row is None:
            raise KeyError('object not found')
        for key, value in parameters.items():
            row[props[key]['source_column']] = cast(value, props[key])
        self.project(typ, rows)
        return self.ingestion.ingest(w, dataset['name'], rows, dataset['primary_key'], dataset_id=dataset['id'], trusted=True)

    @mutation
    def write(self, w, type_id, rows):
        typ = self.store.get('type', type_id, w)
        dataset = self.store.get('dataset', typ['dataset_id'], w)
        mapped = [{**{p['source_column']: cast(r.get(p['name'], r.get(p['source_column'])), p) for p in typ['properties']}, '_lineage': r.get('_lineage', [])} for r in rows]
        pk_prop = next(p for p in typ['properties'] if p['name'] == typ['primary_key'])
        primary = pk_prop['source_column']
        existing = self.store.rows(dataset['revision_id'])
        identities = {str(cast(r.get(primary), pk_prop)): r for r in existing}
        incoming_ids = [str(cast(r.get(primary), pk_prop)) for r in mapped]
        if len(incoming_ids) != len(set(incoming_ids)):
            raise ValueError('Ontology write contains duplicate mapped identities')
        for row, identity in zip(mapped, incoming_ids):
            if identity in identities:
                # Keep the dataset's raw key while matching on the projected typed key.
                row[primary] = identities[identity][primary]
                row = {**identities[identity], **row}
            identities[identity] = row
        self.project(typ, list(identities.values()))
        mapped = [identities[identity] for identity in incoming_ids]
        return self.ingestion.ingest(w, dataset['name'], mapped, primary, 'upsert', dataset['id'], trusted=True)
