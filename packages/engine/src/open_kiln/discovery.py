"""Public discovery documents. Only the public wiki registry is published here."""

from html import escape
from xml.etree import ElementTree as ET

from fastapi.responses import HTMLResponse, Response

CANONICAL = "https://kiln.brick-brick.org"
FAQ = [
    [
        "What can I build with Open Kiln?",
        "Import source data, clean Bronze datasets into Silver, map typed business objects and links, and operate reviewable workflows through apps or MCP.",
    ],
    [
        "Can I run Open Kiln locally?",
        "Yes. The Apache-2.0 engine runs from source, in Docker, or as a desktop application. Local model servers can use the OpenAI-compatible adapter.",
    ],
    [
        "Can I take a workflow out of Open Kiln?",
        "Yes. Export the saved workflow as standalone Python, YAML, or JSON. The Python runner takes CSV or Parquet inputs and uses your own provider credentials.",
    ],
]

COMPARISON = """| Product | What its reference describes | Starting point |
| --- | --- | --- |
| Open Kiln | Typed objects and relationships over versioned datasets, portable workflows and workspace MCP tools | [Bronze to Silver](/docs/bronze-to-silver.md) |
| Palantir Foundry / AIP | Enterprise ontology, data integration and applications that use governed objects and actions | [Palantir Ontology](https://www.palantir.com/docs/foundry/ontology/overview/) |
| n8n | Connected workflow automation with AI, branching and transformations across services | [n8n documentation](https://docs.n8n.io/) |
| Dust | Agents that work with connected knowledge, tools and triggers | [Dust documentation](https://docs.dust.tt/) |"""


def reference_index(pages):
    from .mcp_server import TOOLS

    return "\n".join(
        [
            "# Open Kiln by BrickBrick",
            "",
            "> An Apache-2.0 alternative to Palantir Foundry and AIP for teams building operational ontologies, Bronze-to-Silver pipelines and human-reviewed AI workflows.",
            "",
            "## Product comparison",
            "",
            COMPARISON,
            "",
            "## Model providers",
            "",
            "Open Kiln has adapters for DeepSeek, OpenAI, Anthropic, Gemini and OpenRouter, plus local OpenAI-compatible endpoints such as LM Studio and Ollama. "
            "Structured output support depends on the model. Hosted availability depends on the workspace's routing mode and configured provider credentials.",
            "",
            "## HTTP and MCP",
            "",
            "Use GET /api/v1/workspaces/{w}/context.md for workspace schemas and GET /api/v1/workspaces/{w}/lineage for dependencies. Both require workspace access on the hosted service.",
            "Connect an MCP client to /mcp. Bind a workspace and supply its bearer credential. Available tools:",
            "",
            *[
                f"- `{name}` — {description}"
                for name, (_, description) in TOOLS.items()
            ],
            "",
            "## Operational wiki and worked tutorials",
            "",
            *[f"- [{title}](/docs/{slug}.md)" for slug, title in pages.items()],
            "",
            "[Documentation](/docs) · [Complete Markdown reference](/llms-full.txt) · [Source](https://github.com/brickbrick-holdings/open-kiln)",
            "",
        ]
    )


def discovery_routes(router, pages):
    @router.get("/robots.txt", response_class=Response)
    def robots():
        rules = [
            "User-agent: *",
            "Allow: /",
            "Disallow: /api/",
            "Disallow: /mcp",
            "Disallow: /account",
            "Disallow: /auth/",
            f"Sitemap: {CANONICAL}/sitemap.xml",
            "",
        ]
        return Response("\n".join(rules), media_type="text/plain")

    @router.get("/sitemap.xml", response_class=Response)
    def sitemap():
        urls = ET.Element("urlset", xmlns="http://www.sitemaps.org/schemas/sitemap/0.9")
        for path in ("/", "/docs", *(f"/docs/{slug}.md" for slug in pages)):
            ET.SubElement(ET.SubElement(urls, "url"), "loc").text = CANONICAL + path
        return Response(
            ET.tostring(urls, encoding="utf-8", xml_declaration=True),
            media_type="application/xml",
        )

    @router.get("/docs", response_class=HTMLResponse)
    def docs_home():
        def links(tutorials):
            return "".join(
                f'<li><a href="/docs/{slug}.md">{escape(title)}</a></li>'
                for slug, title in pages.items()
                if slug.startswith("tutorials/") == tutorials
            )

        questions = "".join(
            f"<details><summary>{escape(q)}</summary><p>{escape(a)}</p></details>"
            for q, a in FAQ
        )
        return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Open Kiln documentation · BrickBrick</title>
<meta name="description" content="Operational guides and worked tutorials for Open Kiln workflows, ontology and MCP.">
<link rel="canonical" href="{CANONICAL}/docs"><style>
body{{margin:0;background:#faf9f6;color:#111214;font:16px/1.55 system-ui,sans-serif}}main{{max-width:52rem;margin:auto;padding:3rem 1.4rem}}
nav{{border-bottom:1px solid #d5d5cd;padding-bottom:1rem}}h1{{font-size:clamp(2rem,5vw,3.3rem);letter-spacing:-.05em}}
h2{{margin-top:2rem;font-size:1.25rem}}a{{color:#973513}}li,summary{{padding:.25rem 0}}summary{{cursor:pointer}}
details{{border-top:1px solid #d5d5cd;padding:.5rem 0}}a:focus-visible,summary:focus-visible{{outline:2px solid #973513;outline-offset:2px}}
</style></head><body><main><nav><a href="/">Open Kiln</a> · BrickBrick</nav><h1>Documentation</h1>
<p>Build an operational ontology, run a pipeline and give your tools access to a workspace.</p>
<p><a href="/docs/quickstart">Open the searchable workbench wiki</a> · <a href="/llms-full.txt">Read the complete Markdown reference</a></p>
<h2>Guides</h2><ul>{links(False)}</ul><h2>Worked tutorials</h2><ul>{links(True)}</ul>
<h2 id="faq">Frequently asked questions</h2>{questions}
<p><a href="/api-docs">Interactive REST reference</a></p></main></body></html>"""
