"""Small synchronous client for Open Kiln. No provider keys or third-party dependencies."""
from __future__ import annotations

import json
import mimetypes
import secrets
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

__all__ = ["OpenKiln", "OpenKilnError"]


class OpenKilnError(RuntimeError):
    def __init__(self, status: int, detail: Any):
        self.status, self.detail = status, detail
        super().__init__(detail if isinstance(detail, str) else f"Open Kiln returned HTTP {status}")


def _id(value: str) -> str:
    return quote(value, safe="")


class OpenKiln:
    def __init__(self, base_url: str = "http://127.0.0.1:8000", token: str | None = None, timeout: float = 120):
        self.base_url, self.token, self.timeout = base_url.rstrip("/"), token, timeout

    def request(self, method: str, path: str, body: Any = None, *, raw: bytes | None = None, content_type: str | None = None) -> Any:
        headers = {"Accept": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        payload = raw if raw is not None else json.dumps(body).encode() if body is not None else None
        if payload is not None:
            headers["Content-Type"] = content_type or "application/json"
        request = Request(f"{self.base_url}/api/v1{path}", data=payload, headers=headers, method=method)
        try:
            with urlopen(request, timeout=self.timeout) as response:
                return json.load(response)
        except HTTPError as error:
            try:
                detail = json.load(error).get("detail", error.reason)
            except (ValueError, AttributeError):
                detail = error.reason
            raise OpenKilnError(error.code, detail) from None

    def health(self) -> dict:
        return self.request("GET", "/health")

    def workspaces(self) -> list[dict]:
        return self.request("GET", "/workspaces")

    def create_workspace(self, name: str) -> dict:
        return self.request("POST", "/workspaces", {"name": name})

    def seed(self, workspace: str) -> dict:
        return self.request("POST", f"/workspaces/{_id(workspace)}/seed", {})

    def datasets(self, workspace: str) -> list[dict]:
        return self.request("GET", f"/workspaces/{_id(workspace)}/datasets")

    def lineage(self, workspace: str) -> dict:
        return self.request("GET", f"/workspaces/{_id(workspace)}/lineage")

    def preview_workflow(self, workspace: str, spec: dict) -> dict:
        return self.request("POST", f"/workspaces/{_id(workspace)}/workflows/preview", spec)

    def ingest_rows(self, workspace: str, name: str, rows: list[dict], **options: Any) -> dict:
        return self.request("POST", f"/workspaces/{_id(workspace)}/ingest/rows", {"name": name, "rows": rows, **options})

    def ingest_file(self, workspace: str, path: str | Path, name: str | None = None) -> dict:
        path = Path(path)
        boundary = f"open-kiln-{secrets.token_hex(16)}"
        # JSON quoting prevents quotes/newlines in filenames from becoming multipart headers.
        filename = json.dumps(path.name, ensure_ascii=True)
        parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename={filename}\r\nContent-Type: {mimetypes.guess_type(path.name)[0] or "application/octet-stream"}\r\n\r\n'.encode(), path.read_bytes(), b"\r\n"]
        if name is not None:
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="name"\r\n\r\n{name}\r\n'.encode())
        parts.append(f"--{boundary}--\r\n".encode())
        return self.request("POST", f"/workspaces/{_id(workspace)}/ingest/file", raw=b"".join(parts), content_type=f"multipart/form-data; boundary={boundary}")

    def dataset(self, workspace: str, dataset: str, limit: int = 100, offset: int = 0) -> dict:
        return self.request("GET", f"/workspaces/{_id(workspace)}/datasets/{_id(dataset)}?limit={limit}&offset={offset}")

    def workflows(self, workspace: str) -> list[dict]:
        return self.request("GET", f"/workspaces/{_id(workspace)}/workflows")

    def create_workflow(self, workspace: str, spec: dict) -> dict:
        return self.request("POST", f"/workspaces/{_id(workspace)}/workflows", spec)

    def update_workflow(self, workspace: str, workflow: str, spec: dict) -> dict:
        return self.request("PUT", f"/workspaces/{_id(workspace)}/workflows/{_id(workflow)}", spec)

    def run_workflow(self, workspace: str, workflow: str) -> dict:
        return self.request("POST", f"/workspaces/{_id(workspace)}/workflows/{_id(workflow)}/run?sync=true", {})

    def queue_workflow(self, workspace: str, workflow: str) -> dict:
        return self.request("POST", f"/workspaces/{_id(workspace)}/workflows/{_id(workflow)}/run", {})

    def cancel_run(self, workspace: str, run: str) -> dict:
        return self.request("POST", f"/workspaces/{_id(workspace)}/runs/{_id(run)}/cancel", {})

    def step_page(self, workspace: str, run: str, node: str, side: str, offset: int = 0, limit: int = 100) -> dict:
        return self.request("GET", f"/workspaces/{_id(workspace)}/runs/{_id(run)}/steps/{_id(node)}?side={quote(side, safe='')}&offset={offset}&limit={limit}")

    def runs(self, workspace: str) -> list[dict]:
        return self.request("GET", f"/workspaces/{_id(workspace)}/runs")

    def run(self, workspace: str, run: str) -> dict:
        return self.request("GET", f"/workspaces/{_id(workspace)}/runs/{_id(run)}")

    def replay(self, workspace: str, run: str, fresh: bool = False) -> dict:
        return self.request("POST", f"/workspaces/{_id(workspace)}/runs/{_id(run)}/replay?sync=true", {"fresh": fresh})

    def create_object_type(self, workspace: str, spec: dict) -> dict:
        return self.request("POST", f"/workspaces/{_id(workspace)}/ontology/types", spec)

    def objects(self, workspace: str, type_id: str, query: str = "") -> dict:
        return self.request("GET", f"/workspaces/{_id(workspace)}/objects/{_id(type_id)}?q={quote(query, safe='')}")

    def create_action(self, workspace: str, spec: dict) -> dict:
        return self.request("POST", f"/workspaces/{_id(workspace)}/ontology/actions", spec)

    def execute_action(self, workspace: str, action: str, record_id: str, parameters: dict | None = None) -> dict:
        return self.request("POST", f"/workspaces/{_id(workspace)}/actions/{_id(action)}/execute", {"record_id": record_id, "parameters": parameters or {}})
