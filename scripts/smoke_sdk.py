#!/usr/bin/env python3
"""Run both SDKs against a real isolated local engine (no external provider calls)."""
from __future__ import annotations

import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from urllib.error import URLError

from dev import stop

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages" / "sdk" / "python"))
from open_kiln_sdk import OpenKiln, OpenKilnError


def main():
    token = secrets.token_urlsafe(32)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    python = ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.exists():
        python = Path(sys.executable)
    kiln = OpenKiln(url, token, timeout=30)
    options = {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    with tempfile.TemporaryDirectory(prefix="kiln-sdk-") as temporary:
        data = Path(temporary)
        with (data / "engine.log").open("w", encoding="utf-8") as log:
            process = subprocess.Popen([str(python), "-m", "open_kiln", "--host", "127.0.0.1", "--port", str(port), "--data-dir", str(data / "state")], cwd=ROOT, env=dict(os.environ, OPEN_KILN_TOKEN=token, OPEN_KILN_DATA_DIR=str(data / "state"), OPEN_KILN_WEB_DIR=""), stdout=log, stderr=subprocess.STDOUT, **options)
            try:
                for _ in range(120):
                    if process.poll() is not None:
                        raise RuntimeError("SDK test engine exited")
                    try:
                        kiln.health()
                        break
                    except (URLError, TimeoutError):
                        time.sleep(0.25)
                else:
                    raise RuntimeError("SDK test engine never became ready")
                try:
                    OpenKiln(url).workspaces()
                except OpenKilnError as error:
                    assert error.status == 401
                else:
                    raise AssertionError("Python SDK did not surface authentication failure")
                w = kiln.create_workspace("Python SDK verification")["id"]
                dataset = kiln.ingest_rows(w, "Invoices", [{"id":"A", "balance":5},{"id":"B","balance":0}], primary_key="id")
                assert kiln.dataset(w, dataset["id"])["total"] == 2
                upload = data / "upload.csv"
                upload.write_text("id,balance\nC,7\n", encoding="utf-8")
                assert kiln.ingest_file(w, upload)["row_count"] == 1
                flow = kiln.create_workflow(w, {"name":"Positive", "dataset_id":dataset["id"],"nodes":[{"id":"filter","type":"filter","label":"Positive balance","inputs":[],"config":{"column":"balance","operator":"gt","value":0}}]})
                run = kiln.run_workflow(w, flow["id"])
                spec = {key: flow[key] for key in ("name", "dataset_id", "nodes")}
                assert len(kiln.preview_workflow(w, spec)["rows"]) == 1
                assert any(node["entity_id"] == dataset["id"] for node in kiln.lineage(w)["nodes"])
                assert run["status"] == "completed", run.get("error")
                assert run["steps"][-1]["output_count"] == 1
                assert kiln.run(w, run["id"])["id"] == run["id"]
                assert kiln.replay(w, run["id"])["status"] == "completed"
                typ = kiln.create_object_type(w, {"name":"Invoice","dataset_id":dataset["id"],"primary_key":"id","properties":[{"name":"id","source_column":"id","type":"string"},{"name":"balance","source_column":"balance","type":"number"}]})
                action = kiln.create_action(w, {"name":"Adjust","object_type_id":typ["id"],"kind":"update","execution_mode":"auto","config":{"allowed_properties":["balance"]}})
                assert kiln.execute_action(w, action["id"], "A", {"balance":8})["status"] == "completed"
                assert next(row for row in kiln.objects(w, typ["id"])["rows"] if row["id"] == "A")["balance"] == 8
                print("Python SDK smoke passed against real engine: auth, multipart, rows, workflow, replay, objects, actions.", flush=True)
                subprocess.run(["node", str(ROOT / "packages" / "sdk" / "tests" / "smoke.mjs")], check=True, cwd=ROOT, env=dict(os.environ, OPEN_KILN_TEST_URL=url, OPEN_KILN_TEST_TOKEN=token))
            except BaseException:
                log.flush()
                print((data / "engine.log").read_text(encoding="utf-8", errors="replace")[-12000:].replace(token, "[redacted]"), file=sys.stderr)
                raise
            finally:
                stop(process)


if __name__ == "__main__":
    main()
