"""Runtime bundled into a downloaded Python export."""
import argparse
import csv
import hashlib
import json
import os
import re
import sys
import tempfile
import uuid
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

import duckdb
import httpx


LIMIT = 100_000


def local_name(label):
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", label).strip("-")[:60] or "output"
    return slug + "-" + hashlib.sha256(label.encode()).hexdigest()[:10]


def check_count(rows):
    if len(rows) > LIMIT:
        raise ValueError("Dataset or step exceeds 100,000 rows")
    return rows


def load_rows(path):
    path = Path(path)
    if path.suffix.lower() == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as src:
            data = csv.DictReader(src)
            if not data.fieldnames or len(set(data.fieldnames)) != len(data.fieldnames):
                raise ValueError("CSV requires unique column names")
            rows = []
            for row in data:
                if None in row:
                    raise ValueError("CSV row contains more values than columns")
                rows.append({k: scalar(v) for k, v in row.items()})
                check_count(rows)
            return rows
    if path.suffix.lower() == ".parquet":
        with duckdb.connect(":memory:") as db:
            fetched = db.execute("SELECT to_json(t) FROM read_parquet(?) AS t LIMIT 100001", [str(path)]).fetchall()
        return [json.loads(value) for value, in check_count(fetched)]
    raise ValueError("Inputs must be local .csv or .parquet files")


def save_parquet(path, rows):
    """Write to a temporary sibling so a failed conversion leaves the previous revision intact."""
    check_count(rows)
    with tempfile.TemporaryDirectory(dir=path.parent) as scratch:
        tmp = Path(scratch) / "dataset.parquet"
        with duckdb.connect(":memory:") as db:
            if rows:
                source = Path(scratch) / "rows.ndjson"
                with source.open("w", encoding="utf-8") as dst:
                    for row in rows:
                        dst.write(json.dumps(row, allow_nan=False, ensure_ascii=False) + "\n")
                db.execute("CREATE TEMP TABLE exported AS SELECT * FROM read_json_auto(?,format='newline_delimited',sample_size=-1)", [str(source)])
                db.execute("COPY exported TO ? (FORMAT PARQUET)", [str(tmp)])
            elif path.exists():
                db.execute("CREATE TEMP TABLE exported AS SELECT * FROM read_parquet(?) LIMIT 0", [str(path)])
                db.execute("COPY exported TO ? (FORMAT PARQUET)", [str(tmp)])
            else:
                db.execute("COPY (SELECT CAST(NULL AS JSON) AS _lineage WHERE FALSE) TO ? (FORMAT PARQUET)", [str(tmp)])
        os.replace(tmp, path)


def network_request(method, url, body=None, headers=None):
    with httpx.Client(timeout=30, follow_redirects=False, trust_env=False) as client:
        with client.stream(method, url, json=body if method != "GET" else None, headers=headers) as res:
            res.raise_for_status()
            content = bytearray()
            for chunk in res.iter_bytes():
                content.extend(chunk)
                if len(content) > 25 * 1024 * 1024:
                    raise ValueError("Network response exceeds 25 MiB")
            return bytes(content), res.headers.get("content-type", "")


def ordered_nodes(nodes):
    by_id = {node["id"]: node for node in nodes}
    complete, visiting, ordered = set(), set(), []
    def visit(ident):
        if ident in complete:
            return
        if ident in visiting or ident not in by_id:
            raise ValueError("Invalid workflow graph")
        visiting.add(ident)
        for parent in by_id[ident]["inputs"]:
            visit(parent)
        visiting.remove(ident)
        complete.add(ident)
        ordered.append(by_id[ident])
    for node in nodes:
        visit(node["id"])
    return ordered


def tag(rows, run_id, node_id):
    return [{**r, "_lineage": [*r.get("_lineage", []), {"run_id": run_id, "node_id": node_id}]} for r in rows]


class LocalRun:
    def __init__(self, args):
        self.run_id = uuid.uuid4().hex
        self.directory = args.output_dir
        self.directory.mkdir(parents=True, exist_ok=True)
        self.origins = set(args.allow_http_origin)
        self.datasets = {}
        self.paths = {}
        self.materialized = {}
        self.primary_keys = {}
        flow = DOCUMENT["workflow"]
        self.input_ids = {flow["dataset_id"]} | {n["config"]["dataset_id"] for n in flow["nodes"] if n["type"] == "join"}
        for binding in args.dataset:
            ident, separator, value = binding.partition("=")
            if not separator or ident not in DOCUMENT["datasets"] or ident in self.paths:
                raise ValueError("--dataset requires a unique declared ID=PATH")
            self.paths[ident] = Path(value)
        self.paths[DOCUMENT["workflow"]["dataset_id"]] = args.input

    def dataset(self, ident):
        if ident not in self.datasets:
            if ident not in self.paths:
                raise ValueError(f"Bind dataset {ident} ({DOCUMENT['datasets'][ident]['name']}) with --dataset {ident}=PATH")
            rows = load_rows(self.paths[ident])
            self.datasets[ident] = [{**row, "_lineage": [{"dataset_id": ident, "row": i}]} for i, row in enumerate(rows)]
        return self.datasets[ident]

    def target_id(self, name):
        matches = [ident for ident, item in DOCUMENT["datasets"].items() if item["name"] == name]
        if len(matches) > 1:
            raise ValueError(f"More than one dataset is named {name!r}")
        return next(iter(matches), None)

    def latest(self, ident):
        name = DOCUMENT["datasets"][ident]["name"]
        path = self.directory / ("dataset-" + local_name(name) + ".parquet")
        return load_rows(path) if path.exists() else self.dataset(ident)

    def write(self, name, rows, mode, primary=None, target=None):
        path = self.directory / ("dataset-" + local_name(name) + ".parquet")
        target = target or self.target_id(name)
        previous = path.exists() or target is not None
        primary = primary or self.primary_keys.get(name) or DOCUMENT["datasets"].get(target, {}).get("primary_key")
        existing = []
        if mode != "replace":
            if path.exists():
                existing = load_rows(path)
            elif target is not None:
                existing = self.dataset(target)
        if mode == "upsert":
            if not primary:
                raise ValueError("Upsert requires a primary key")
            indexed = self.index(existing, primary)
            indexed.update(self.index(rows, primary, allow_repeated=previous))
            result = list(indexed.values())
        else:
            result = existing + rows
        if primary:
            self.index(result, primary)
        save_parquet(path, result)
        self.materialized[name] = path.name
        self.primary_keys[name] = primary

    @staticmethod
    def index(rows, key, allow_repeated=False):
        indexed = {}
        for row in rows:
            value = row.get(key)
            if value is None or isinstance(value, (dict, list)) or (not allow_repeated and str(value) in indexed):
                raise ValueError(f"Expected distinct, non-null scalar values in {key}")
            indexed[str(value)] = row
        return indexed

    def ontology(self, ident):
        typ = DOCUMENT["object_types"][ident]
        projected = [{**{prop["name"]: cast(row.get(prop["source_column"]), prop) for prop in typ["properties"]},
                      "_lineage": row.get("_lineage", [])} for row in self.latest(typ["dataset_id"])]
        self.index(projected, typ["primary_key"])
        return projected

    def execute(self, node, rows):
        typ, cfg = node["type"], node["config"]
        if typ in ROW_TRANSFORMS:
            if typ == "join":
                ident = cfg["dataset_id"]
                return transform_rows(typ, cfg, rows, self.dataset(ident), DOCUMENT["datasets"][ident]["schema"])
            return transform_rows(typ, cfg, rows)
        if typ == "deduplicate":
            kept, rejected = deduplicate_rows(rows, cfg)
            if cfg.get("quarantine_dataset_name"):
                name = cfg["quarantine_dataset_name"]
                if self.target_id(name) in self.input_ids:
                    raise ValueError("The quarantine dataset must be separate from workflow input datasets")
                self.write(name, tag(rejected, self.run_id, node["id"]), "replace")
            return kept
        if typ == "write_dataset":
            self.write(cfg["dataset_name"], tag(rows, self.run_id, node["id"]), cfg.get("mode", "replace"), cfg.get("primary_key"))
            return rows
        external_write = typ == "write_ontology" or (typ == "http" and cfg["method"] == "POST")
        if external_write and node.get("execution_mode", "draft_review") == "draft_review":
            if rows:
                dest = self.directory / ("review-" + self.run_id + "-" + local_name(node["id"]) + ".json")
                dest.write_text(json.dumps({"status": "pending", "node": node, "rows": rows}, indent=2), encoding="utf-8")
            return []
        if typ == "write_ontology":
            obj = DOCUMENT["object_types"][cfg["object_type_id"]]
            properties = obj["properties"]
            pk_prop = next(p for p in properties if p["name"] == obj["primary_key"])
            pk = pk_prop["source_column"]
            existing = self.latest(obj["dataset_id"])
            mapped = [{**{p["source_column"]: cast(row.get(p["name"], row.get(p["source_column"])), p) for p in properties},
                       "_lineage": row.get("_lineage", [])} for row in rows]
            self.index(mapped, pk)
            by_id = {str(cast(r[pk], pk_prop)): r for r in existing}
            if len(by_id) != len(existing):
                raise ValueError("Ontology primary key must be unique after type conversion")
            for r in mapped:
                prior = by_id.get(str(r[pk]))
                if prior is not None:
                    r[pk] = prior[pk]
            merged = [{**by_id.get(str(cast(r[pk], pk_prop)), {}), **r} for r in mapped]
            name = DOCUMENT["datasets"][obj["dataset_id"]]["name"]
            self.write(name, tag(merged, self.run_id, node["id"]), "upsert", pk, obj["dataset_id"])
            return rows
        if typ == "http":
            target = urlsplit(cfg["url"])
            if target.scheme not in {"http", "https"} or target.username or target.password or not target.hostname:
                raise ValueError("Invalid HTTP node destination")
            origin = target.scheme + "://" + target.netloc
            if origin not in self.origins:
                raise ValueError(f"Authorize the configured HTTP node with --allow-http-origin {origin}")
            output = []
            for row in rows:
                body = {k: row.get(k) for k in cfg.get("body_columns", [])}
                raw, content_type = network_request(cfg["method"], cfg["url"], body)
                output.append({**row, cfg["output_column"]: json.loads(raw) if "json" in content_type else raw.decode("utf-8")})
            return output
        if typ in {"ai_extract", "ai_enrich", "ai_classify"}:
            schema = cfg.get("output_schema")
            if typ == "ai_classify":
                schema = {"type": "object", "properties": {"classification": {"type": "string", "enum": cfg["labels"]},
                          "confidence": {"type": "number", "minimum": 0, "maximum": 1}},
                          "required": ["classification", "confidence"], "additionalProperties": False}
            output = []
            linked = self.ontology(cfg["context_type_id"]) if typ == "ai_enrich" and cfg.get("context_type_id") else None
            for row in rows:
                context = {"row": {k: v for k, v in row.items() if k != "_lineage"}, "source": row[cfg["source_column"]]}
                if linked is not None:
                    prop = cfg.get("context_property")
                    context["ontology_context"] = [r for r in linked if not prop or r.get(prop) == row.get(prop)][:100]
                value = ai_generate(cfg["prompt"], schema, context)
                if typ == "ai_classify":
                    value["needs_review"] = value["confidence"] < cfg["threshold"]
                output.append({**row, **value})
            return output
        raise ValueError(f"Unknown node {typ}")

    def run(self):
        flow = DOCUMENT["workflow"]
        outputs = {}
        nodes = ordered_nodes(flow["nodes"])
        parents = {parent for node in nodes for parent in node["inputs"]}
        source = self.dataset(flow["dataset_id"])
        leaves = {}
        for node in nodes:
            rows = [r for parent in node["inputs"] for r in outputs[parent]] if node["inputs"] else source
            try:
                output = self.execute(node, rows)
            except Exception as exc:
                raise RuntimeError(f"Node {node['id']} ({node['type']}): {exc}") from exc
            outputs[node["id"]] = tag(check_count(output), self.run_id, node["id"])
            if node["id"] not in parents:
                filename = "result-" + local_name(node["id"]) + ".parquet"
                save_parquet(self.directory / filename, outputs[node["id"]])
                leaves[node["id"]] = filename
        if not nodes:
            save_parquet(self.directory / "result.parquet", source)
            leaves["input"] = "result.parquet"
        manifest = {"run_id": self.run_id, "workflow": flow["name"], "outputs": leaves, "datasets": self.materialized}
        (self.directory / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        print(json.dumps(manifest))


def main():
    parser = argparse.ArgumentParser(description="Execute the exported workflow on local CSV or Parquet inputs.",
        epilog="AI reads OPEN_KILN_AI_PROVIDER, OPEN_KILN_AI_MODEL and the provider API key from the environment. "
               "Set OPEN_KILN_AI_BASE_URL and OPEN_KILN_CUSTOM_AI_KEY for a custom endpoint. "
               "Draft writes produce local review JSON. Automatic ontology writes materialize the mapped local dataset; "
               "workspace link constraints and review approvals require the live engine. See manifest.json for output filenames.")
    parser.add_argument("input", type=Path, help="Root dataset CSV or Parquet")
    parser.add_argument("--dataset", action="append", default=[], metavar="ID=PATH",
                        help="Additional join, ontology or existing append/upsert target dataset. Bindings: " + ", ".join(
                            f"{ident} ({item['name']})" for ident, item in DOCUMENT["datasets"].items()))
    parser.add_argument("--output-dir", type=Path, default=Path("kiln-output"))
    parser.add_argument("--allow-http-origin", action="append", default=[], metavar="ORIGIN",
                        help="Explicitly allow GET/automatic POST nodes to call this exact HTTP(S) origin")
    LocalRun(parser.parse_args()).run()


if __name__ == "__main__":
    main()
