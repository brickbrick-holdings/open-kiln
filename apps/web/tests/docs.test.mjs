import assert from "node:assert/strict";
import { readFile, readdir } from "node:fs/promises";
import { after, before, test } from "node:test";
import { fileURLToPath } from "node:url";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

let server, docs, context, wikiIndex;
const wiki = new URL("../../../docs/wiki/", import.meta.url);
before(async () => {
  server = await createServer({
    root: fileURLToPath(new URL("../", import.meta.url)),
    configFile: false,
    appType: "custom",
    esbuild: { jsx: "automatic" },
    server: { middlewareMode: true, watch: null, hmr: false, ws: false },
    optimizeDeps: { noDiscovery: true },
    logLevel: "error",
  });
  docs = await server.ssrLoadModule("/src/Docs.tsx");
  wikiIndex = await server.ssrLoadModule("/src/wiki.ts");
  ({ AppContext: context } = await server.ssrLoadModule("/src/ui.tsx"));
});
after(async () => {
  await server?.close();
});

test("the documentation sidebar covers every canonical page and names the current one", async () => {
  const files = (await readdir(wiki, { recursive: true }))
    .filter((file) => file.endsWith(".md"))
    .map((file) => file.replaceAll("\\", "/"))
    .sort();
  assert.deepEqual(docs.topics.map(([id]) => id + ".md").sort(), files);
  const html = renderToStaticMarkup(
    createElement(
      context.Provider,
      { value: { navigate() {} } },
      createElement(docs.default, { slug: "ontology" }),
    ),
  );
  assert.match(html, /aria-label="Documentation pages"/);
  assert.match(html, /href="\/docs\/ontology" aria-current="page"/);
  assert.match(html, /href="\/docs\/ontology\.md"/);
  assert.match(html, /Copy page as Markdown/);
  assert.match(html, /aria-label="Search documentation"/);
  for (const group of ["Guides", "Worked tutorials", "Reference"])
    assert.ok(html.includes('aria-label="' + group + '"'));
});

test("the article renders canonical Markdown and keeps inter-page links inside the wiki", async () => {
  const markdown = await readFile(new URL("quickstart.md", wiki), "utf8");
  const html = renderToStaticMarkup(
    createElement(docs.DocsArticle, { markdown, navigate() {} }),
  );
  assert.ok(html.includes(markdown.split("\n")[0].slice(2).trim() + "</h1>"));
  assert.match(html, /href="\/docs\/bronze-to-silver"/);
  assert.doesNotMatch(html, /href="\/docs\/bronze-to-silver\.md"/);
});

test("section links and full-text hits share stable anchors for repeated and formatted headings", () => {
  const source =
    "# Operator handbook\n\n## Audit `rows`\n\nFirst section.\n\n## Audit **rows**\n\nFind a remittance discrepancy.\n\n```text\n## No heading\n```";
  const page = wikiIndex.indexMarkdown(source);
  assert.deepEqual(
    page.headings.map((h) => h.id),
    ["operator-handbook", "audit-rows", "audit-rows-1"],
  );
  const hits = wikiIndex.searchWiki(
    [{ slug: "tutorials/test", title: "Operations", page }],
    "remittance discrepancy",
  );
  assert.equal(hits[0].id, "audit-rows-1");
  assert.match(hits[0].snippet, /remittance discrepancy/);
  const html = renderToStaticMarkup(
    createElement(docs.DocsArticle, { markdown: source, navigate() {} }),
  );
  assert.match(html, /<h2 id="audit-rows-1"/);
});

test("code is highlighted and copyable, table headers render, and nested links keep fragments", () => {
  const markdown =
    '# Tutorial\n\n```python\nprint("sample")\n```\n\n| Field | Type |\n|---|---|\n| ID | int |\n\n[Other tutorial](./agency-ops-hub.md#schedule)\n\n[Core guide](../ontology.md)';
  const html = renderToStaticMarkup(
    createElement(docs.DocsArticle, {
      markdown,
      slug: "tutorials/invoice-po-reconciliation",
      navigate() {},
    }),
  );
  assert.match(html, /hljs-string/);
  assert.match(html, /aria-label="Copy code"/);
  assert.match(html, /<th>Field<\/th>/);
  assert.match(html, /href="\/docs\/tutorials\/agency-ops-hub#schedule"/);
  assert.match(html, /href="\/docs\/ontology"/);
});
