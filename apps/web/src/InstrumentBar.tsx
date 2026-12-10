import { useEffect, useRef, useState } from "react";
import {
  ArrowUpRight,
  Check,
  ChevronDown,
  ChevronRight,
  Command,
  CircleHelp,
  Plug,
  Search,
  SlidersHorizontal,
} from "lucide-react";
import type { Dataset, Ontology, Row, Workspace } from "./api";
import { api } from "./api";
import { Dialog, useApp, useResource } from "./ui";
import { McpConnect } from "./Connections";
import { OnboardingChecklist } from "./OnboardingChecklist";

import { stages } from "./workbenchNavigation";
type Entry = { id: string; label: string; group: string; to: string };
export function DocsLink({ active }: { active: boolean }) {
  const { navigate } = useApp();
  return <a className="docs-link" href="/docs/quickstart" aria-label="Docs"
    aria-current={active ? "page" : undefined} data-kiln-action="open-docs"
    onClick={(event) => {
      if (event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return;
      event.preventDefault();
      navigate("/docs/quickstart");
    }}><CircleHelp size={15} aria-hidden="true" /><span>Docs</span></a>;
}
export function Brand() {
  return (
    <div className="brand-lockup">
      <span className="kiln-mark" aria-hidden="true">
        <i />
        <i />
        <i />
      </span>
      <strong>Open Kiln</strong>
      <span className="brand-maker">BrickBrick</span>
    </div>
  );
}
export function InstrumentBar({
  active,
  path,
  chooseWorkspace,
  settings,
  openSettings,
}: {
  active: Workspace | null;
  path: string;
  chooseWorkspace: () => void;
  settings: boolean;
  openSettings: () => void;
}) {
  const { navigate, version } = useApp();
  const base = active ? "/workspaces/" + encodeURIComponent(active.id) : null;
  const datasets = useResource<Dataset[]>(base && base + "/datasets");
  const ontology = useResource<Ontology>(base && base + "/ontology");
  const workflows = useResource<Row[]>(base && base + "/workflows");
  const views = useResource<Row[]>(base && base + "/views");
  const provider = useResource<Row>(base && base + "/settings/ai");
  const deployment = useResource<Row>("/health");
  const [runCounts, setRunCounts] = useState<{active: number; total: number} | null>(null);
  const [dialog, setDialog] = useState<"commands" | "mcp" | null>(null);
  useEffect(() => {
    let live = true,
      fetching = false;
    setRunCounts(null);
    async function poll() {
      if (!base || fetching || document.hidden) return;
      fetching = true;
      try {
        const runs = await api<Row[]>(base + "/runs");
        if (live)
          setRunCounts({ active: runs.filter((r) => ["queued", "running"].includes(r.status)).length,
            total: runs.length });
      } catch {
        if (live) setRunCounts(null);
      } finally {
        fetching = false;
      }
    }
    void poll();
    const timer = window.setInterval(poll, 12000);
    window.addEventListener("focus", poll);
    return () => {
      live = false;
      clearInterval(timer);
      window.removeEventListener("focus", poll);
    };
  }, [base, version]);
  useEffect(() => {
    function shortcut(e: KeyboardEvent) {
      if (active && (e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setDialog((old) => (old === "commands" ? null : "commands"));
      }
    }
    window.addEventListener("keydown", shortcut);
    return () => window.removeEventListener("keydown", shortcut);
  }, [active]);
  const counts = [
    datasets.data?.length,
    ontology.data?.object_types.length,
    workflows.data?.length,
    views.data?.length,
    runCounts?.active,
  ];
  const entries: Entry[] = [
    ...stages.map((s) => ({
      id: s.url,
      label: s.name,
      group: "Stage",
      to: s.url,
    })),
    ...(datasets.data ?? []).map((d) => ({
      id: d.id,
      label: d.name,
      group: "Dataset",
      to: "/data?dataset=" + encodeURIComponent(d.id),
    })),
    ...(ontology.data?.object_types ?? []).map((t) => ({
      id: t.id,
      label: t.name,
      group: "Object type",
      to: "/ontology?type=" + encodeURIComponent(t.id),
    })),
    ...(workflows.data ?? []).map((w) => ({
      id: w.id,
      label: w.name,
      group: "Workflow",
      to: "/workflows?workflow=" + encodeURIComponent(w.id),
    })),
    ...(views.data ?? []).map((v) => ({
      id: v.id,
      label: v.name,
      group: "App",
      to: "/apps?view=" + encodeURIComponent(v.id),
    })),
    ...(ontology.data?.actions ?? []).map((a) => ({
      id: a.id,
      label: a.name,
      group: "Action",
      to:
        "/ontology?type=" +
        encodeURIComponent(a.object_type_id) +
        "&action=" +
        encodeURIComponent(a.id),
    })),
  ];
  const configured = Boolean(provider.data?.model);
  return (
    <>
      <header className="instrument-bar">
        <div className="instrument-identity">
          <Brand />
          <button
            className="workspace-trigger"
            data-kiln-action="open-workspaces"
            aria-label={active ? `Choose workspace, current ${active.name}` : "Choose workspace"}
            aria-haspopup="dialog"
            onClick={chooseWorkspace}
          >
            <span>{active?.name ?? "Workspaces"}</span>
            <ChevronDown size={13} />
          </button>
        </div>
        <nav className="stage-rail" aria-label="Workflow stages">
          {stages.map((s, i) => (
            <a
              key={s.url}
              href={s.url}
              data-kiln-action="navigate-stage"
              data-kiln-stage={s.id}
              aria-label={s.name}
              className={s.url === path ? "active" : ""}
              aria-current={s.url === path ? "page" : undefined}
              onClick={(e) => {
                e.preventDefault();
                if (active) navigate(s.url);
                else chooseWorkspace();
              }}
            >
              <span className="stage-index">{i + 1}.</span>
              {s.name}
              {s.id !== "lineage" && <small title={s.name === "Runs" ? "Active runs" : s.name}>
                {counts[i] ?? "—"}
              </small>}
            </a>
          ))}
        </nav>
        <div className="instrument-controls">
          <DocsLink active={path === "/docs"} />
          <button
            data-kiln-action="command-palette"
            aria-label="Command palette"
            title="Command palette (Ctrl+K)"
            disabled={!active}
            onClick={() => setDialog("commands")}
          >
            <Command size={14} />
            <kbd>Ctrl K</kbd>
          </button>
          <button
            data-kiln-action="mcp-connect"
            title="MCP Connect"
            aria-label="MCP Connect"
            disabled={!active}
            onClick={() => setDialog("mcp")}
          >
            <Plug size={14} />
            <span>MCP Connect</span>
          </button>
          <button
            data-kiln-action="ai-provider-settings"
            className="provider-toggle"
            aria-expanded={settings}
            disabled={!active}
            aria-label="AI provider settings"
            onClick={openSettings}
            title={
              configured
                ? "Configured model: " + provider.data?.model
                : "Provider settings"
            }
          >
            <i className={configured ? "configured" : ""} />
            <span>{provider.data?.model || "Provider"}</span>
            <SlidersHorizontal size={13} />
          </button>
          {(deployment.data?.mode === "cloud" ||
            import.meta.env.VITE_CLOUD_MODE === "true") && (
            <a aria-label="Account" data-kiln-action="account" href="/account" className="account-link">
              Account <ArrowUpRight size={12} />
            </a>
          )}
        </div>
      </header>
      {active && path !== "/docs" && <OnboardingChecklist
        key={active.id}
        workspaceId={active.id}
        counts={datasets.data && ontology.data && views.data && runCounts ? {
          datasets: datasets.data.length, types: ontology.data.object_types.length,
          views: views.data.length, runs: runCounts.total,
        } : null}
        openMcp={() => setDialog("mcp")}
      />}
      {dialog === "commands" && active && (
        <CommandPalette
          entries={entries}
          onClose={() => setDialog(null)}
          go={(to) => {
            navigate(to);
            setDialog(null);
          }}
        />
      )}
      {dialog === "mcp" && active && (
        <Dialog title="MCP Connect" onClose={() => setDialog(null)}>
          <McpConnect workspaceId={active.id} />
        </Dialog>
      )}
    </>
  );
}

function CommandPalette({
  entries,
  onClose,
  go,
}: {
  entries: Entry[];
  onClose: () => void;
  go: (path: string) => void;
}) {
  const [query, setQuery] = useState("");
  const [index, setIndex] = useState(0);
  const list = useRef<HTMLDivElement>(null);
  const words = query.trim().toLowerCase().split(/\s+/);
  const matches = entries.filter((entry) => {
    const label = (entry.group + " " + entry.label).toLowerCase();
    return words.every((word) => label.includes(word));
  });
  useEffect(() => {
    list.current
      ?.querySelector('[aria-selected="true"]')
      ?.scrollIntoView({ block: "nearest" });
  }, [index]);
  return (
    <Dialog
      title="Command palette"
      onClose={onClose}
      className="command-dialog"
    >
      <div className="palette-input">
        <Search size={17} />
        <input
          data-kiln-action="edit-search-workspace"
          data-dialog-focus
          role="combobox"
          aria-expanded
          aria-autocomplete="list"
          aria-controls="palette-options"
          aria-activedescendant={
            matches[index] ? "palette-" + index : undefined
          }
          aria-label="Search workspace"
          value={query}
          placeholder="Search this workspace…"
          onChange={(e) => {
            setQuery(e.target.value);
            setIndex(0);
          }}
          onKeyDown={(e) => {
            if (e.key === "ArrowDown" || e.key === "ArrowUp") {
              e.preventDefault();
              setIndex((i) =>
                Math.max(
                  0,
                  Math.min(
                    matches.length - 1,
                    i + (e.key === "ArrowDown" ? 1 : -1),
                  ),
                ),
              );
            } else if (e.key === "Enter" && matches[index]) {
              e.preventDefault();
              go(matches[index].to);
            }
          }}
        />
      </div>
      <div
        className="palette-results"
        role="listbox"
        id="palette-options"
        ref={list}
      >
        {matches.map((e, i) => (
          <button
            type="button"
            tabIndex={-1}
            role="option"
            aria-label={`${e.group}: ${e.label}`}
            data-kiln-action="open-command-result"
            data-kiln-entity="command-result"
            data-kiln-id={e.id}
            aria-selected={i === index}
            id={"palette-" + i}
            key={e.to}
            onClick={() => go(e.to)}
          >
            <span>{e.label}</span>
            <small>{e.group}</small>
            <ChevronRight size={12} />
          </button>
        ))}
        {!matches.length && <p className="inline-empty">No matches</p>}
      </div>
    </Dialog>
  );
}
export function ActiveWorkspace({ selected }: { selected: boolean }) {
  return selected ? <Check size={14} aria-label="Current workspace" /> : null;
}
