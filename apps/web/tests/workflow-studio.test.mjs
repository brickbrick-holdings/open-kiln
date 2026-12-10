import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { fileURLToPath } from "node:url";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

let server, fields, exporter, context, automation;
before(async () => {
  server = await createServer({
    root: fileURLToPath(new URL("../", import.meta.url)),
    configFile: false,
    appType: "custom",
    esbuild: { jsx: "automatic" },
    server: { middlewareMode: true, hmr: false, watch: null },
    optimizeDeps: { noDiscovery: true },
    logLevel: "error",
  });
  ({ WorkflowDatasetFields: fields } = await server.ssrLoadModule("/src/WorkflowDatasetFields.tsx"));
  exporter = await server.ssrLoadModule("/src/WorkflowExport.tsx");
  automation = await server.ssrLoadModule("/src/WorkflowAutomation.tsx");
  ({ AppContext: context } = await server.ssrLoadModule("/src/ui.tsx"));
});
after(async () => { await server?.close(); });

test("saved triggers render exact dataset selections, the cron schedule and its timezone", () => {
  const html = renderToStaticMarkup(createElement(automation.WorkflowTriggers, {
    workflow: { dataset_id: "b", nodes: [{ type: "join", config: { dataset_id: "j" } }],
      triggers: [{ type: "on_ingest", dataset_id: "j" }, { type: "cron", schedule: "weekly", timezone: "America/Chicago" }] },
    datasets: [{ id: "b", name: "Bronze" }, { id: "j", name: "Locations" }], change: () => {},
  }));
  assert.match(html, /aria-label="Run on revision of Locations" checked/);
  assert.doesNotMatch(html, /aria-label="Run on revision of Bronze" checked/);
  assert.match(html, /value="weekly"/);
  assert.match(html, /value="America\/Chicago"/);
});

test("unavailable previews display the reason and omit misleading zero counts", () => {
  const html = renderToStaticMarkup(createElement(automation.ImpactSummary, { impact: {
    status: "unavailable", added: 0, modified: 0, removed: 0, failed: 0, quarantined: 0,
    targets: [], issues: [{ node_id: "fetch", reason: "External call skipped" }],
  } }));
  assert.match(html, /unavailable preview/);
  assert.match(html, /External call skipped/);
  assert.doesNotMatch(html, /\+0/);
});

function renderFields(type, config) {
  return renderToStaticMarkup(createElement(fields, {
    node: { id: "step", type, config },
    datasets: [{ id: "s", name: "Silver suppliers" }],
    onChange: () => {},
  }));
}

test("dedup inspector preserves composite keys, latest ordering and quarantine name", () => {
  const html = renderFields("deduplicate", {
    key_columns: ["vendor", "invoice"], keep: "latest_by_column",
    latest_by_column: "received_at", quarantine_dataset_name: "Exceptions",
  });
  for (const value of ["vendor", "invoice", "received_at", "Exceptions"])
    assert.ok(html.includes(`value="${value}"`));
  assert.match(html, /value="latest_by_column" selected/);
  assert.match(html, /aria-label="Remove key column 2"/);
  assert.doesNotMatch(renderFields("deduplicate", { key_columns: ["vendor"], keep: "last" }), /aria-label="Order column"/);
});

test("dataset inspector offers existing names, all write modes and the configured primary key", () => {
  const html = renderFields("write_dataset", { dataset_name: "Silver suppliers", mode: "upsert", primary_key: "vendor" });
  assert.match(html, /aria-label="Output dataset"/);
  assert.match(html, /<option value="Silver suppliers"/);
  assert.match(html, /value="upsert" selected/);
  for (const mode of ["replace", "append"]) assert.ok(html.includes(`value="${mode}"`));
  assert.match(html, /value="vendor"/);
});

test("workflow export downloads use scoped encoded paths, safe filenames and the selected format", () => {
  const flow = { id: "a/b?", name: "../Invoice & PO" };
  for (const [format, ext] of [["python", "py"], ["yaml", "yaml"], ["json", "json"]]) {
    const file = exporter.workflowExportFile("a workspace", flow, format);
    assert.equal(file.path, `/workspaces/a%20workspace/workflows/a%2Fb%3F/export?format=${format}`);
    assert.equal(file.name, `kiln-Invoice-PO.${ext}`);
  }
  assert.throws(() => exporter.workflowExportFile("w", { name: "Unsaved" }, "json"), /Save/);
});

test("export dropdown offers all formats only for a saved, clean workflow", () => {
  function render(workflow, dirty) {
    return renderToStaticMarkup(createElement(context.Provider, { value: { workspace: { id: "w" }, busy: false } },
      createElement(exporter.WorkflowExport, { workflow, dirty })));
  }
  const saved = { id: "saved", name: "Invoices" };
  const html = render(saved, false);
  assert.doesNotMatch(html, /<select[^>]*disabled/);
  for (const label of ["Python script (.py)", "YAML spec (.yaml)", "JSON (.json)"])
    assert.ok(html.includes(label));
  assert.match(render(saved, true), /<select[^>]*disabled/);
  assert.match(render({ name: "Draft" }, false), /<select[^>]*disabled/);
});
