"""Explicit, idempotent fictional agency sample. No implicit workspace creation."""
from pathlib import Path
from .ingestion import parse_file
from .models import ObjectTypeSpec, WorkflowSpec
from .storage import uid


def seed_workspace(w, store, ingestion, save_type, save_workflow):
    base = Path(__file__).parent / 'sample'
    clients = ingestion.ingest(w, 'Clients', parse_file('clients.csv', (base / 'clients.csv').read_bytes()), 'id')
    invoices = ingestion.ingest(w, 'Invoices', parse_file('invoices.csv', (base / 'invoices.csv').read_bytes()), 'id')
    client_type = save_type(w, ObjectTypeSpec(name='Client', dataset_id=clients['id'], primary_key='id', properties=[{'name': c['name'], 'source_column': c['name'], 'type': 'string'} for c in clients['schema']]))
    invoice_property_types = {'amount': 'number', 'days_overdue': 'number', 'confidence': 'number', 'needs_review': 'boolean'}
    invoice_type = save_type(w, ObjectTypeSpec(name='Invoice', dataset_id=invoices['id'], primary_key='id', properties=[{'name': c['name'], 'source_column': c['name'], 'type': invoice_property_types.get(c['name'], 'string')} for c in invoices['schema']]))
    store.put('link', {'id': uid(), 'name': 'Client invoices', 'source_type_id': client_type['id'], 'target_type_id': invoice_type['id'], 'source_property': 'id', 'target_property': 'client_id', 'cardinality': '1:N', 'match': 'exact', 'threshold': 1}, w)
    store.put('action', {'id': uid(), 'name': 'Mark invoice paid', 'object_type_id': invoice_type['id'], 'kind': 'update', 'config': {'allowed_properties': ['status']}}, w)
    store.put('action', {'id': uid(), 'name': 'Approve triage', 'object_type_id': invoice_type['id'], 'kind': 'update', 'config': {'allowed_properties': ['needs_review']}}, w)
    store.put('view', {'id': uid(), 'name': 'Overdue invoices', 'object_type_id': invoice_type['id'], 'kind': 'table', 'config': {'filters': [{'column': 'days_overdue', 'operator': 'gt', 'value': 30}]}}, w)
    store.put('view', {'id': uid(), 'name': 'AI triage review', 'object_type_id': invoice_type['id'], 'kind': 'review', 'config': {'review_column': 'needs_review'}}, w)
    deterministic = save_workflow(w, WorkflowSpec(name='Overdue client totals', dataset_id=invoices['id'], nodes=[{'id': 'overdue', 'type': 'filter', 'label': 'Overdue more than 30 days', 'inputs': [], 'config': {'column': 'days_overdue', 'operator': 'gt', 'value': 30}}, {'id': 'totals', 'type': 'aggregate', 'label': 'Balance by client', 'inputs': ['overdue'], 'config': {'group_by': ['client_id'], 'aggregations': [{'column': 'amount', 'op': 'sum', 'as': 'balance'}]}}]))
    triage = save_workflow(w, WorkflowSpec(name='AI invoice triage — configure provider before running', dataset_id=invoices['id'], nodes=[{'id': 'triage', 'type': 'ai_classify', 'label': 'Classify invoice notes', 'inputs': [], 'config': {'source_column': 'notes', 'prompt': 'Classify invoice follow-up notes. Return the appropriate route and calibrated confidence.', 'labels': ['routine', 'urgent', 'dispute'], 'threshold': .8}}, {'id': 'persist_triage', 'type': 'write_ontology', 'label': 'Save classifications to invoice review queue', 'inputs': ['triage'], 'config': {'object_type_id': invoice_type['id']}}]))
    result = {'datasets': [clients, invoices], 'object_types': [client_type, invoice_type], 'workflows': [deterministic, triage]}
    store.put('seed', {'id': w, 'datasets': [clients['id'], invoices['id']], 'types': [client_type['id'], invoice_type['id']], 'workflows': [deterministic['id'], triage['id']]}, w)
    return result
