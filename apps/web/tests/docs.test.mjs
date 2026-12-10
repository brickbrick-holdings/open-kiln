import assert from "node:assert/strict";
import { readFile, readdir } from "node:fs/promises";
import { after, before, test } from "node:test";
import { fileURLToPath } from "node:url";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

let server, docs, context;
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
  ({ AppContext: context } = await server.ssrLoadModule("/src/ui.tsx"));
});
after(async () => {
  await server?.close();
});

test("the documentation sidebar covers every canonical page and names the current one", async () => {
  const files = (await readdir(wiki))
    .filter((file) => file.endsWith(".md"))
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
  assert.match(html, /Copy as Markdown/);
});

test("the article renders canonical Markdown and keeps inter-page links inside the wiki", async () => {
  const markdown = await readFile(new URL("quickstart.md", wiki), "utf8");
  const html = renderToStaticMarkup(
    createElement(docs.DocsArticle, { markdown, navigate() {} }),
  );
  assert.match(html, /<h1>Quickstart<\/h1>/);
  assert.match(html, /href="\/docs\/bronze-to-silver"/);
  assert.doesNotMatch(html, /href="\/docs\/bronze-to-silver\.md"/);
});
