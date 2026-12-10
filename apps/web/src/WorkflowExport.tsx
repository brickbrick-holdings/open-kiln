import { apiText } from "./api";
import { useApp } from "./ui";
import type { Workflow } from "./api";

const formats = {
  python: { label: "Python script (.py)", extension: "py", mime: "text/x-python" },
  yaml: { label: "YAML spec (.yaml)", extension: "yaml", mime: "application/yaml" },
  json: { label: "JSON (.json)", extension: "json", mime: "application/json" },
};
type Format = keyof typeof formats;

export function workflowExportFile(workspace: string, workflow: Workflow, format: Format) {
  if (!workflow.id) throw new Error("Save the workflow before exporting.");
  const slug = workflow.name.trim().replace(/[^\p{L}\p{N}_-]+/gu, "-")
    .replace(/^-+|-+$/g, "").slice(0, 80) || "workflow";
  return {
    path: `/workspaces/${encodeURIComponent(workspace)}/workflows/${encodeURIComponent(workflow.id)}/export?format=${format}`,
    name: `kiln-${slug}.${formats[format].extension}`,
    mime: `${formats[format].mime};charset=utf-8`,
  };
}

export function WorkflowExport({ workflow, dirty }: { workflow: Workflow; dirty: boolean }) {
  const { workspace, busy, perform } = useApp();
  async function download(format: Format) {
    if (!workflow.id || dirty) return;
    const file = workflowExportFile(workspace.id, workflow, format);
    const body = await perform(() => apiText(file.path));
    if (body === undefined) return;
    const url = URL.createObjectURL(new Blob([body], { type: file.mime }));
    const link = document.createElement("a");
    link.href = url;
    link.download = file.name;
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  return (
    <select aria-label="Export workflow" data-kiln-action="export-workflow"
      title={dirty || !workflow.id ? "Save the workflow to export it" : "Export workflow"}
      disabled={busy || dirty || !workflow.id} value=""
      onChange={(e) => void download(e.target.value as Format)}>
      <option value="" disabled>Export</option>
      {Object.entries(formats).map(([value, item]) => (
        <option key={value} value={value}>{item.label}</option>
      ))}
    </select>
  );
}
