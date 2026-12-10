from pathlib import Path
from fastapi.testclient import TestClient
from open_kiln.app import create_app
from open_kiln.reference import PAGES


def test_public_reference_and_protected_inventory(tmp_path, monkeypatch):
    monkeypatch.setenv("OPEN_KILN_TOKEN", "docs-test")
    with TestClient(create_app(tmp_path)) as client:
        index = client.get("/llms.txt")
        full = client.get("/llms-full.txt").text
        assert index.status_code == 200
        root = Path(__file__).resolve().parents[3] / "docs/wiki"
        for slug in PAGES:
            path = f"/docs/{slug}.md"
            doc = client.get(path)
            assert path in index.text
            assert doc.headers["content-type"].startswith("text/markdown")
            assert doc.text == (root / (slug + ".md")).read_text(encoding="utf-8")
            assert doc.text in full
        assert client.get("/docs/unknown.md").status_code == 404
        assert client.get("/api/v1/workspaces/fake/context.md").status_code == 401
        client.headers.update({"Authorization": "Bearer docs-test"})
        w = client.post("/api/v1/workspaces", json={"name": "Books"}).json()["id"]
        base = f"/api/v1/workspaces/{w}"
        client.post(
            base + "/ingest/rows",
            json={"name": "Ledger", "rows": [{"id": 1, "note": "private row text"}]},
        ).raise_for_status()
        ctx = client.get(base + "/context.md")
        assert (
            ctx.status_code == 200
            and "Ledger" in ctx.text
            and "note (string)" in ctx.text
        )
        assert "Pending: 0" in ctx.text and "private row text" not in ctx.text

        client.post(base + "/seed").raise_for_status()
        populated = client.get(base + "/context.md")
        populated.raise_for_status()
        for entry in (
            "Clients",
            "Invoice",
            "Client invoices",
            "Overdue client totals",
            "1:N",
        ):
            assert entry in populated.text
        second = client.post("/api/v1/workspaces", json={"name": "Separate"}).json()[
            "id"
        ]
        isolated = client.get(f"/api/v1/workspaces/{second}/context.md")
        assert isolated.status_code == 200 and "Ledger" not in isolated.text
