"""Public reference pages and authenticated workspace inventories."""

from collections import Counter
from pathlib import Path
from fastapi import APIRouter, HTTPException
from fastapi.responses import PlainTextResponse

PAGES = {
    "quickstart": "Quickstart",
    "bronze-to-silver": "Bronze to Silver",
    "ontology": "Ontology",
    "workflows": "Workflows",
    "mcp": "Model Context Protocol",
    "self-hosting": "Self-hosting",
    "export": "Workflow export",
    "api": "API reference",
}


class Markdown(PlainTextResponse):
    media_type = "text/markdown"


def page(slug):
    if slug not in PAGES:
        raise HTTPException(404, "Unknown documentation page")
    packaged = Path(__file__).parent / "wiki"
    root = (
        packaged
        if packaged.is_dir()
        else Path(__file__).resolve().parents[4] / "docs" / "wiki"
    )
    return (root / (slug + ".md")).read_text(encoding="utf-8")


def index():
    return "\n".join(
        [
            "# Open Kiln",
            "",
            "Workspace ingestion, ontology, reviewable workflows, MCP and portable workflow export.",
            "Use /api/v1/workspaces/{w}/context.md with a workspace credential for its live schema inventory.",
            "MCP is available at /mcp. The complete public reference is at /llms-full.txt.",
            "",
            *[f"- [{title}](/docs/{slug}.md)" for slug, title in PAGES.items()],
            "",
        ]
    )


def label(value):
    # Flatten tenant-defined labels to one line. No raw rows, prompts or credentials in inventories.
    return " ".join(str(value).splitlines())


def reference_router(store):
    router = APIRouter()

    @router.get("/llms.txt", response_class=PlainTextResponse)
    def short_reference():
        return index()

    @router.get("/llms-full.txt", response_class=PlainTextResponse)
    def full_reference():
        return index() + "\n" + "\n\n".join(page(slug) for slug in PAGES)

    @router.get("/docs/{slug}.md", response_class=Markdown)
    def wiki(slug: str):
        return page(slug)

    @router.get("/api/v1/workspaces/{w}/context.md", response_class=Markdown)
    def context(w: str):
        workspace = store.get("workspace", w)
        lines = [
            f"# {label(workspace['name'])}",
            "",
            f"Workspace ID: {w}",
            "",
            "## Datasets",
            "",
        ]
        for data in store.list("dataset", w):
            fields = ", ".join(
                f"{label(c['name'])} ({label(c['type'])})"
                for c in data.get("schema", [])
            )
            lines.append(
                f"- {label(data['name'])} [{data['id']}], {data['row_count']} rows. Columns: {fields}"
            )
        lines += ["", "## Object types", ""]
        for obj in store.list("type", w):
            props = ", ".join(
                f"{label(p['name'])} ({label(p['type'])})"
                for p in obj.get("properties", [])
            )
            lines.append(
                f"- {label(obj['name'])} [{obj['id']}], dataset {obj['dataset_id']}, key {label(obj['primary_key'])}. Properties: {props}"
            )
        lines += ["", "## Link types", ""]
        for link in store.list("link", w):
            lines.append(
                f"- {label(link['name'])}: {link['source_type_id']}.{label(link['source_property'])} to {link['target_type_id']}.{label(link['target_property'])} ({link['cardinality']})"
            )
        lines += ["", "## Workflows", ""]
        for flow in store.list("workflow", w):
            steps = ", ".join(label(node["type"]) for node in flow.get("nodes", []))
            lines.append(
                f"- {label(flow['name'])} [{flow['id']}], dataset {flow['dataset_id']}. Steps: {steps}"
            )
        counts = Counter(r["status"] for r in store.list("review", w))
        lines += ["", "## Review queue", "", f"Pending: {counts.pop('pending', 0)}"]
        lines.extend(
            f"- {label(status)}: {count}" for status, count in sorted(counts.items())
        )
        return "\n".join(lines) + "\n"

    return router
