"""Export a saved workspace workflow without embedding rows or credentials."""
import ast
import json
import re
from importlib import resources
from pprint import pformat

from fastapi import Response

from .models import WorkflowSpec


def _yaml_scalar(value):
    text = json.dumps(value, ensure_ascii=False, allow_nan=False)
    return re.sub(r"[\x7f-\x9f\u2028\u2029\ud800-\udfff\ufffe\uffff]",
                  lambda m: f"\\u{ord(m.group()):04x}", text)


def _yaml(value, level=0):
    """Write YAML 1.2 block collections with JSON-quoted scalar values and keys."""
    pad = "  " * level
    if not isinstance(value, (dict, list)) or not value:
        return pad + _yaml_scalar(value)
    items = value.items() if isinstance(value, dict) else enumerate(value)
    lines = []
    for key, child in items:
        label = _yaml_scalar(key) + ":" if isinstance(value, dict) else "-"
        if isinstance(child, (dict, list)) and child:
            lines.extend((pad + label, _yaml(child, level + 1)))
        else:
            lines.append(pad + label + " " + _yaml_scalar(child))
    return "\n".join(lines)


def workflow_document(store, workspace, ident):
    flow = store.get("workflow", ident, workspace)
    spec = WorkflowSpec.model_validate({k: flow[k] for k in WorkflowSpec.model_fields if k in flow})
    input_ids = {spec.dataset_id}
    target_names = set()
    types = {}
    for node in spec.nodes:
        if node.type == "join":
            input_ids.add(node.config["dataset_id"])
        if node.type == "write_dataset":
            target_names.add(node.config["dataset_name"])
        if node.type == "deduplicate" and node.config.get("quarantine_dataset_name"):
            target_names.add(node.config["quarantine_dataset_name"])
        type_id = node.config.get("object_type_id") or node.config.get("context_type_id")
        if type_id and type_id not in types:
            item = store.get("type", type_id, workspace)
            types[type_id] = {k: item[k] for k in ("name", "dataset_id", "primary_key", "properties")}
            input_ids.add(item["dataset_id"])
    if target_names:
        input_ids.update(item["id"] for item in store.list("dataset", workspace) if item["name"] in target_names)
    datasets = {}
    for dataset_id in sorted(input_ids):
        item = store.get("dataset", dataset_id, workspace)
        datasets[dataset_id] = {"name": item["name"], "schema": item["schema"], "primary_key": item.get("primary_key")}
    return {"format": "open-kiln-workflow", "schema_version": 1, "workflow_version": flow["version"],
            "workflow": spec.model_dump(exclude_none=True), "datasets": datasets, "object_types": types}


def _source(module):
    return resources.files("open_kiln").joinpath(module + ".py").read_text(encoding="utf-8")


def _function_source(module, name):
    source = _source(module)
    definition = next(n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name == name)
    return ast.get_source_segment(source, definition)


def python_script(document):
    kinds = {node["type"] for node in document["workflow"]["nodes"]}
    dependencies = ["duckdb>=1.2,<2", "httpx>=0.28,<1", "pydantic>=2.10,<3"]
    sections = [_source("row_ops"), _function_source("ingestion", "scalar")]
    if "deduplicate" in kinds:
        sections.append(_source("silver"))
    if "regex" in kinds:
        dependencies.append("regex")
    if any(kind.startswith("ai_") for kind in kinds):
        dependencies.append("jsonschema>=4.23,<5")
        sections.extend((_source("structured"), _source("portable_ai")))
    if kinds & {"write_ontology", "ai_enrich"}:
        sections.append(_function_source("ontology", "cast"))
    # Limit the embedded literal to JSON data and quote every user-provided string.
    payload = pformat(json.loads(json.dumps(document, allow_nan=False)), sort_dicts=False, width=100)
    return ("#!/usr/bin/env python3\n# /// script\n# requires-python = \">=3.11\"\n# dependencies = "
            + json.dumps(dependencies) + "\n# ///\n"
            + '"""Run with uv run workflow.py INPUT.csv --output-dir output. See --help for bindings."""\n'
            + "DOCUMENT = " + payload + "\n\n"
            + "\n\n".join(sections + [_source("portable_runtime")]))


def export_workflow(store, workspace, ident, format):
    document = workflow_document(store, workspace, ident)
    if format == "python":
        body, media, ext = python_script(document), "text/x-python", "py"
    elif format == "yaml":
        body, media, ext = _yaml(document) + "\n", "application/yaml", "yaml"
    else:
        body, media, ext = json.dumps(document, ensure_ascii=False, indent=2, allow_nan=False) + "\n", "application/json", "json"
    return Response(body, media_type=media, headers={
        "Content-Disposition": f'attachment; filename="workflow.{ext}"',
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    })
