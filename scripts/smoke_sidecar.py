#!/usr/bin/env python3
"""Exercise a real frozen engine in a temporary workspace, then kill its process tree."""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from dev import stop


async def smoke_mcp(executable: Path, port: int, workspace: str, token: str):
    from mcp import Client, StdioServerParameters
    server = StdioServerParameters(
        command=str(executable), args=["--mcp-stdio", "--workspace", workspace,
                                      "--url", f"http://127.0.0.1:{port}/mcp"],
        env={"OPEN_KILN_TOKEN": token},
    )
    async with Client(server, read_timeout_seconds=60) as client:
        assert "query_objects" in {tool.name for tool in (await client.list_tools()).tools}
        result = await client.call_tool("list_datasets")
        assert not result.is_error and json.loads(result.content[0].text)["total"] >= 1


def main() -> None:
    executable = Path(sys.argv[1]).resolve(strict=True)
    token = secrets.token_urlsafe(32)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    origin = f"http://127.0.0.1:{port}"
    base = origin + "/api/v1"

    def download(path, authenticated=False):
        headers = {"Authorization": f"Bearer {token}"} if authenticated else {}
        with urlopen(Request(origin + path, headers=headers), timeout=30) as response:
            return response.read().decode("utf-8")

    def request(method: str, path: str, body=None, authenticated=True):
        headers = {"Accept": "application/json"}
        if authenticated:
            headers["Authorization"] = f"Bearer {token}"
        if body is not None:
            headers["Content-Type"] = "application/json"
        with urlopen(Request(base + path, method=method, headers=headers, data=json.dumps(body).encode() if body is not None else None), timeout=30) as response:
            return json.load(response)

    options = {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    with tempfile.TemporaryDirectory(prefix="open-kiln-smoke-") as directory:
        log_path = Path(directory) / "engine.log"
        with log_path.open("w", encoding="utf-8") as log:
            child = subprocess.Popen([str(executable), "--host", "127.0.0.1", "--port", str(port), "--data-dir", str(Path(directory) / "data")], env=dict(os.environ, OPEN_KILN_TOKEN=token, OPEN_KILN_DATA_DIR=str(Path(directory) / "data"), OPEN_KILN_WEB_DIR=""), cwd=directory, stdout=log, stderr=subprocess.STDOUT, **options)
            try:
                deadline = time.monotonic() + 90
                while time.monotonic() < deadline:
                    if child.poll() is not None:
                        raise RuntimeError(f"Frozen engine exited ({child.returncode})")
                    try:
                        if request("GET", "/health")["status"] == "ok":
                            break
                    except (URLError, TimeoutError):
                        time.sleep(0.25)
                else:
                    raise RuntimeError("Frozen engine never became healthy")
                try:
                    request("GET", "/workspaces", authenticated=False)
                except HTTPError as error:
                    assert error.code == 401, f"Wrong unauthenticated status: {error.code}"
                else:
                    raise AssertionError("Engine allowed unauthenticated workspace access")
                index = download("/llms.txt")
                export_page = download("/docs/export.md")
                assert "/docs/export.md" in index and export_page.startswith("# ")
                assert export_page.strip() in download("/llms-full.txt")
                workspace = request("POST", "/workspaces", {"name": "Frozen runtime verification"})["id"]
                prefix = f"/workspaces/{workspace}"
                dataset = request("POST", prefix + "/ingest/rows", {"name": "Smoke invoices", "primary_key": "id", "rows": [{"id":"A", "balance":5}, {"id":"B", "balance":0}]})
                workflow = request("POST", prefix + "/workflows", {"name": "Unpaid invoices", "dataset_id": dataset["id"], "nodes": [
                    {"id": "positive", "type": "filter", "label": "Positive balance", "inputs": [],
                     "config": {"column": "balance", "operator": "gt", "value": 0}},
                    {"id": "unique", "type": "deduplicate", "label": "Unique invoices", "inputs": ["positive"],
                     "config": {"key_columns": ["id"]}},
                ]})
                run = request("POST", prefix + f'/workflows/{workflow["id"]}/run?sync=true', {})
                assert run["status"] == "completed", run.get("error")
                assert run["steps"][-1]["output_count"] == 1, run
                export_path = "/api/v1" + prefix + f'/workflows/{workflow["id"]}/export?format=python'
                script = Path(directory) / "unpaid.py"
                script.write_text(download(export_path, authenticated=True), encoding="utf-8")
                invoices = Path(directory) / "invoices.csv"
                invoices.write_text("id,balance\nD,12\nD,18\nE,0\n", encoding="utf-8")
                output = Path(directory) / "exported"
                result = subprocess.run([sys.executable, "-I", str(script), str(invoices), "--output-dir", str(output)],
                                        cwd=directory, check=True, capture_output=True, text=True, timeout=45)
                import duckdb
                parquet = output / json.loads(result.stdout)["outputs"]["unique"]
                with duckdb.connect() as db:
                    assert db.execute("SELECT id, balance FROM read_parquet(?)", [str(parquet)]).fetchall() == [("D", 12)]
                replay = request("POST", prefix + f'/runs/{run["id"]}/replay?sync=true', {})
                assert replay["status"] == "completed", replay.get("error")
                object_type = request("POST", prefix + "/ontology/types", {"name":"Invoice", "dataset_id":dataset["id"], "primary_key":"id", "properties":[{"name":"id","source_column":"id","type":"string","required":True},{"name":"balance","source_column":"balance","type":"number"}]})
                action = request("POST", prefix + "/ontology/actions", {"name":"Adjust balance","object_type_id":object_type["id"],"kind":"update","execution_mode":"auto","config":{"allowed_properties":["balance"]}})
                receipt = request("POST", prefix + f'/actions/{action["id"]}/execute', {"record_id":"A","parameters":{"balance":8}})
                assert receipt["status"] == "completed", receipt
                sample = request("POST", prefix + "/seed", {})
                assert sample["datasets"], "Frozen runtime did not include sample files"
                ai_flow = next(flow for flow in sample["workflows"] if any(node["type"] == "ai_classify" for node in flow["nodes"]))
                assert ai_flow["nodes"][-1]["type"] == "write_ontology", "Sample AI workflow is not connected to ontology"
                ai_export = download("/api/v1" + prefix + f'/workflows/{ai_flow["id"]}/export?format=python', authenticated=True)
                compile(ai_export, "sample-ai-workflow.py", "exec")
                review = next(view for view in request("GET", prefix + "/views") if view["kind"] == "review")
                assert request("GET", prefix + f'/views/{review["id"]}/rows')["total"] == 0, "Sample review queue contains fabricated initial AI results"
                asyncio.run(smoke_mcp(executable, port, workspace, token))
                ontology = request("GET", prefix + "/ontology")
                assert any("approve" in action["name"].lower() and action["kind"] == "update" for action in ontology["actions"]), "Sample review queue has no approval action"
                print("Frozen engine smoke passed: auth, public reference, downloaded CLI execution, AI script generation, "
                      "ingest, deterministic run, replay, ontology action, packaged seed and MCP.", flush=True)
            except BaseException:
                log.flush()
                print(log_path.read_text(encoding="utf-8", errors="replace")[-12000:].replace(token, "[redacted]"), file=sys.stderr)
                raise
            finally:
                stop(child)


if __name__ == "__main__":
    main()
