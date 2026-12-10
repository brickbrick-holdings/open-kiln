"""Run a downloaded workflow in a separate Python process using only portable assets."""
import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import duckdb
from fastapi.testclient import TestClient
import pytest

from open_kiln.app import create_app


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.delenv("OPEN_KILN_TOKEN", raising=False)
    monkeypatch.setenv("OPEN_KILN_ALLOWED_HOSTS", "127.0.0.1")
    with TestClient(create_app(tmp_path / "engine")) as client:
        def post(path, value):
            r = client.post("/api/v1" + path, json=value)
            assert r.status_code == 200, r.text
            return r.json()
        w = post("/workspaces", {"name": "Export QA"})["id"]
        base = f"/workspaces/{w}"
        ds = post(base + "/ingest/rows", {"name": "Raw", "rows": [{"sku": "original-secret-value", "qty": 2}]})
        yield client, post, base, ds["id"]


def node(ident, kind, cfg, *parents):
    return {"id": ident, "label": ident, "type": kind, "config": cfg, "inputs": list(parents)}


def run_script(tmp_path, response, data, *flags, env=None):
    assert response.status_code == 200, response.text
    assert "import open_kiln" not in response.text and "from open_kiln" not in response.text
    p = tmp_path / "download.py"
    p.write_text(response.text, encoding="utf-8")
    result = subprocess.run([sys.executable, "-I", str(p), str(data), "--output-dir", str(tmp_path / "out"), *flags],
                            cwd=tmp_path, env=env, text=True, capture_output=True, timeout=35)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def parquet(path):
    with duckdb.connect(":memory:") as db:
        return [json.loads(row) for row, in db.execute("SELECT to_json(t) FROM read_parquet(?) t", [str(path)]).fetchall()]


def test_export_formats_execute_branching_join_and_materialize(api, tmp_path):
    client, post, base, root = api
    ref = post(base + "/ingest/rows", {"name": "Prices", "rows": [{"sku": "A", "price": 4}]})["id"]
    spec = {"name": "Vendor\n' pipeline", "dataset_id": root, "nodes": [
        node("dedup", "deduplicate", {"key_columns": ["sku"], "quarantine_dataset_name": "Rejected"}),
        node("products", "join", {"dataset_id": ref, "left_on": "sku", "right_on": "sku", "how": "inner"}, "dedup"),
        node("total", "formula", {"column": "amount", "expression": "qty * price"}, "products"),
        node("save", "write_dataset", {"dataset_name": "Silver", "primary_key": "sku", "mode": "upsert"}, "total"),
        node("positive", "filter", {"column": "qty", "operator": "gt", "value": 0}, "dedup"),
    ]}
    wf = post(base + "/workflows", spec)
    route = "/api/v1" + base + f"/workflows/{wf['id']}/export"
    doc = client.get(route).json()
    assert doc["schema_version"] == 1 and doc["workflow"]["name"] == spec["name"]
    assert doc["datasets"][ref]["schema"][0]["name"] == "sku"
    assert "original-secret-value" not in json.dumps(doc)
    yml = client.get(route, params={"format": "yaml"})
    assert yml.headers["content-type"].startswith("application/yaml")
    assert '"schema_version": 1' in yml.text and '"quarantine_dataset_name": "Rejected"' in yml.text
    assert client.get(route, params={"format": "exe"}).status_code == 422
    wrong = post("/workspaces", {"name": "Other"})["id"]
    assert client.get(f"/api/v1/workspaces/{wrong}/workflows/{wf['id']}/export").status_code == 404
    primary = tmp_path / "input.csv"
    primary.write_text("sku,qty\nA,3\nA,5\n,9\n", encoding="utf-8")
    prices = tmp_path / "prices.parquet"
    with duckdb.connect() as db:
        db.execute("COPY (SELECT 'A' AS sku, 4 AS price) TO ? (FORMAT PARQUET)", [str(prices)])
    script = client.get(route, params={"format": "python"})
    assert script.headers["content-disposition"].endswith('.py"')
    doc = run_script(tmp_path, script, primary, "--dataset", f"{ref}={prices}")
    assert set(doc["outputs"]) == {"save", "positive"}
    out = tmp_path / "out"
    silver = parquet(out / doc["datasets"]["Silver"])
    assert len(silver) == 1 and silver[0]["amount"] == 12
    assert any(x.get("node_id") == "save" and x.get("run_id") == doc["run_id"] for x in silver[0]["_lineage"])
    assert {r["_quarantine_reason"] for r in parquet(out / doc["datasets"]["Rejected"])} == {"duplicate_key","null_key"}
    primary.write_text("sku,qty\nA,7\n", encoding="utf-8")
    run_script(tmp_path, script, primary, "--dataset", f"{ref}={prices}")
    assert [r["amount"] for r in parquet(out / doc["datasets"]["Silver"])] == [28]


def test_export_deduplicate_mixed_scalar_keys_before_upsert(api, tmp_path):
    client, post, base, root = api
    workflow = post(base + "/workflows", {"name": "Mixed keys", "dataset_id": root, "nodes": [
        node("clean", "deduplicate", {"key_columns": ["sku"], "quarantine_dataset_name": "Rejected"}),
        node("save", "write_dataset", {"dataset_name": "Silver", "mode": "upsert", "primary_key": "sku"}, "clean"),
    ]})
    source = tmp_path / "mixed.parquet"
    with duckdb.connect() as db:
        db.execute("CREATE TABLE mixed (sku JSON, label VARCHAR)")
        db.executemany("INSERT INTO mixed VALUES (?, ?)", [("1", "numeric"), ('"1"', "string")])
        db.execute("COPY mixed TO ? (FORMAT PARQUET)", [str(source)])
    assert [r["sku"] for r in parquet(source)] == [1, "1"]
    script = client.get("/api/v1" + base + f"/workflows/{workflow['id']}/export?format=python")
    manifest = run_script(tmp_path, script, source)
    out = tmp_path / "out"
    assert [r["label"] for r in parquet(out / manifest["datasets"]["Silver"])] == ["numeric"]
    rejected = parquet(out / manifest["datasets"]["Rejected"])
    assert [(r["label"], r["_quarantine_reason"]) for r in rejected] == [("string", "duplicate_key")]


def test_export_ai_validates_and_external_write_remains_draft(api, tmp_path):
    client, post, base, root = api
    received = []
    class Provider(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            received.append(body)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"choices": [{"message": {"content": '{"classification":"ok","confidence":0.8}'}}]}).encode())
    server = ThreadingHTTPServer(("127.0.0.1", 0), Provider)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        flow = post(base + "/workflows", {"name": "AI QA", "dataset_id": root, "nodes": [
            node("classify", "ai_classify", {"source_column": "sku", "prompt": "Classify the item", "labels": ["ok"], "threshold": .9}),
            node("draft", "http", {"method": "POST", "url": f"http://127.0.0.1:{server.server_port}/update", "output_column": "reply"}, "classify")]})
        script = client.get("/api/v1" + base + f"/workflows/{flow['id']}/export?format=python")
        data = tmp_path / "sample.csv"
        data.write_text("sku\nA\n", encoding="utf-8")
        env = dict(os.environ, OPEN_KILN_AI_PROVIDER="local", OPEN_KILN_AI_BASE_URL=f"http://127.0.0.1:{server.server_port}/v1")
        run_script(tmp_path, script, data, env=env)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    assert len(received) == 1 and received[0]["response_format"]["type"] == "json_schema"
    draft = json.loads(next((tmp_path / "out").glob("review-*.json")).read_text())
    assert draft["status"] == "pending" and draft["rows"][0]["needs_review"] is True


def test_export_binds_existing_upsert_target_and_retains_ontology_identity(api, tmp_path):
    client, post, base, root = api
    target = post(base + "/ingest/rows", {"name": "Inventory", "primary_key": "raw_id",
        "rows": [{"raw_id": "001", "qty": 1, "note": "private inventory"}]})
    obj = post(base + "/ontology/types", {"name": "Item", "dataset_id": target["id"], "primary_key": "sku",
        "properties": [{"name": "sku", "source_column": "raw_id", "type": "integer", "required": True},
                       {"name": "qty", "source_column": "qty", "type": "integer"}]})
    write = node("update", "write_ontology", {"object_type_id": obj["id"]})
    write["execution_mode"] = "auto"
    flow = post(base + "/workflows", {"name": "Apply inventory", "dataset_id": root, "nodes": [write]})
    url = "/api/v1" + base + f"/workflows/{flow['id']}/export"
    script = client.get(url, params={"format": "python"})
    incoming, existing = tmp_path / "incoming.csv", tmp_path / "local.csv"
    incoming.write_text("sku,qty\n1,7\n", encoding="utf-8")
    existing.write_text("raw_id,qty,note\n001,2,local inventory\n002,4,spare\n", encoding="utf-8")
    doc = run_script(tmp_path, script, incoming, "--dataset", f"{target['id']}={existing}")
    output = tmp_path / "out" / doc["datasets"]["Inventory"]
    assert [(r["raw_id"], r["qty"], r["note"]) for r in parquet(output)] == [
        ("001", 7, "local inventory"), ("002", 4, "spare")]

    flow = post(base + "/workflows", {"name": "Upsert by existing key", "dataset_id": root, "nodes": [
        node("upsert", "write_dataset", {"dataset_name": "Inventory", "mode": "upsert"})]})
    url = "/api/v1" + base + f"/workflows/{flow['id']}/export"
    assert client.get(url).json()["datasets"][target["id"]]["primary_key"] == "raw_id"
    incoming.write_text("raw_id,qty\n001,6\n001,9\n", encoding="utf-8")
    run_script(tmp_path, client.get(url, params={"format": "python"}), incoming)
    assert [(r["raw_id"], r["qty"]) for r in parquet(output)] == [("001", 9), ("002", 4)]
