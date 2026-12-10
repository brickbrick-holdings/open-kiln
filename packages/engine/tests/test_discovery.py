import json
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree as ET

from fastapi.testclient import TestClient
from open_kiln.app import create_app
from open_kiln.discovery import CANONICAL, FAQ
from open_kiln.mcp_server import TOOLS
from open_kiln.reference import PAGES


class Head(HTMLParser):
    def __init__(self):
        super().__init__()
        self.meta = {}
        self.links = {}
        self.ld = ""
        self.in_ld = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta":
            self.meta[a.get("name") or a.get("property")] = a.get("content")
        if tag == "link":
            self.links[a.get("rel")] = a.get("href")
        if tag == "script":
            self.in_ld = a.get("type") == "application/ld+json"

    def handle_endtag(self, tag):
        if tag == "script":
            self.in_ld = False

    def handle_data(self, data):
        if self.in_ld:
            self.ld += data


def test_public_discovery_contract(tmp_path, monkeypatch):
    monkeypatch.setenv("OPEN_KILN_TOKEN", "private-workspace")
    source = Path(__file__).resolve().parents[3] / "apps/web"
    with TestClient(create_app(tmp_path, web_dir=source)) as client:
        head = Head()
        head.feed(client.get("/").text)
        assert head.links["canonical"] == CANONICAL + "/"
        assert (
            "Foundry" in head.meta["description"]
            and head.meta["twitter:card"] == "summary_large_image"
        )
        assert (source / "public" / head.meta["og:image"].split("/")[-1]).is_file()
        entities = {item["@type"]: item for item in json.loads(head.ld)["@graph"]}
        assert entities["SoftwareApplication"]["name"] == "Open Kiln"
        home = client.get("/docs")
        assert home.status_code == 200 and "Worked tutorials" in home.text
        assert [
            [q["name"], q["acceptedAnswer"]["text"]]
            for q in entities["FAQPage"]["mainEntity"]
        ] == FAQ
        assert all(question in home.text for question, _ in FAQ)
        robots = client.get("/robots.txt")
        assert (
            robots.text.startswith("User-agent: *")
            and CANONICAL + "/sitemap.xml" in robots.text
        )
        sitemap = client.get("/sitemap.xml")
        assert sitemap.headers["content-type"].startswith("application/xml")
        urls = {e.text for e in ET.fromstring(sitemap.content).findall("{*}url/{*}loc")}
        assert urls == {
            CANONICAL + "/",
            CANONICAL + "/docs",
            *(f"{CANONICAL}/docs/{p}.md" for p in PAGES),
        }
        index = client.get("/llms.txt").text
        assert all(
            name in index
            for name in [*TOOLS, "Dust", "Palantir", "n8n", "Ollama", "OpenRouter"]
        )
        assert client.get("/api-docs").status_code == 200
        assert client.get("/docs/tutorials/missing.md").status_code == 404
