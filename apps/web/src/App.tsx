import { lazy, Suspense, useCallback, useEffect, useRef, useState } from "react";
import {
  ArrowRight,
  Download,
  FolderOpen,
  Plus,
  Upload,
  X,
} from "lucide-react";
import { api, asError, initializeConnection, post, setSessionConnection } from "./api";
import { ErrorBanner } from "./ErrorBanner";
import type { Row, Workspace } from "./api";
import {
  AppContext,
  Button,
  DeleteButton,
  Dialog,
  Field,
  Form,
  Inspector,
  ResourceState,
} from "./ui";
import { InstrumentBar, Brand, ActiveWorkspace, DocsLink } from "./InstrumentBar";
import { EngineConnection } from "./Connections";
import { stages, useWorkbenchHelper } from "./workbenchNavigation";
import { Ingest } from "./Ingest";
import { OntologyPage } from "./Ontology";
import { Workflows } from "./Workflows";
import { OperatorApps, Runs, Settings } from "./Operations";

const currentRoute = () => window.location.pathname + window.location.search;
const Docs = lazy(() => import("./Docs"));
const Lineage = lazy(() => import("./Lineage"));
export function App() {
  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [workspace, setWorkspace] = useState<Workspace | null>(null);
  const [ready, setReady] = useState(false),
    [loading, setLoading] = useState(true);
  const [error, setError] = useState<Error | null>(null),
    [toast, setToast] = useState("");
  const [busy, setBusy] = useState(false),
    [version, setVersion] = useState(0);
  const [chooser, setChooser] = useState(false),
    [settings, setSettings] = useState(
      window.location.pathname === "/settings",
    );
  const [name, setName] = useState(""),
    [template, setTemplate] = useState<File | null>(null);
  const [route, setRoute] = useState(currentRoute);
  const [inspection, setInspection] = useState<{
    row: Row;
    title: string;
  } | null>(null);
  const loadGeneration = useRef(0);
  const go = useCallback((to: string) => {
    window.history.pushState({}, "", to);
    setRoute(currentRoute());
    setInspection(null);
    setSettings(false);
  }, []);
  const load = useCallback(async () => {
    const generation = ++loadGeneration.current;
    setLoading(true);
    try {
      const list = await api<Workspace[]>("/workspaces");
      if (generation !== loadGeneration.current) return;
      setWorkspaces(list);
      const saved = localStorage.getItem("open-kiln-workspace");
      setWorkspace(
        (old) =>
          list.find((w) => w.id === (old?.id ?? saved)) ?? list[0] ?? null,
      );
      setError(null);
    } catch (e) {
      if (generation === loadGeneration.current) {
        setError(asError(e));
        setWorkspace(null);
        setWorkspaces([]);
      }
    } finally {
      if (generation === loadGeneration.current) setLoading(false);
    }
  }, []);
  useEffect(() => {
    const pop = () => {
      setRoute(currentRoute());
      setSettings(window.location.pathname === "/settings");
      setInspection(null);
    };
    window.addEventListener("popstate", pop);
    let live = true;
    initializeConnection()
      .then(() => {
        if (live) {
          setReady(true);
          void load();
        }
      })
      .catch((e) => {
        if (live) {
          setError(asError(e));
          setLoading(false);
        }
      });
    return () => {
      live = false;
      window.removeEventListener("popstate", pop);
    };
  }, [load]);
  useEffect(() => {
    if (!toast) return;
    const timer = window.setTimeout(() => setToast(""), 4000);
    return () => window.clearTimeout(timer);
  }, [toast]);
  useEffect(() => {
    if (!settings) return;
    function close(e: KeyboardEvent) {
      if (e.key === "Escape") setSettings(false);
    }
    window.addEventListener("keydown", close);
    return () => window.removeEventListener("keydown", close);
  }, [settings]);
  const perform = useCallback(
    async <T,>(
      work: () => Promise<T>,
      success?: string,
    ): Promise<T | undefined> => {
      setBusy(true);
      setError(null);
      try {
        const result = await work();
        setVersion((v) => v + 1);
        if (success) setToast(success);
        return result;
      } catch (e) {
        setError(asError(e));
        return undefined;
      } finally {
        setBusy(false);
      }
    },
    [],
  );
  const choose = (w: Workspace) => {
    setWorkspace(w);
    localStorage.setItem("open-kiln-workspace", w.id);
    setChooser(false);
    setTemplate(null);
    go("/data");
  };
  const created = (w: Workspace) => {
    setWorkspaces((list) => [...list, w]);
    setName("");
    choose(w);
  };
  const create = async (seed = false) => {
    const result = await perform(
      async () => {
        const w = await post<Workspace>("/workspaces", {
          name: seed ? "Fictional agency workspace" : name.trim(),
        });
        if (seed) {
          try {
            await post("/workspaces/" + w.id + "/seed");
          } catch (e) {
            await load();
            throw e;
          }
        }
        return w;
      },
      seed ? "Sample workspace loaded" : "Workspace created",
    );
    if (result) created(result);
  };
  const importTemplate = async () => {
    if (!template) return;
    const result = await perform(async () => {
      if (template.size > 4 * 1024 * 1024)
        throw Error("Choose a template smaller than 4 MiB.");
      const definition = JSON.parse(await template.text());
      return post<Workspace>("/workspaces/from-template", {
        name: name.trim() || template.name.replace(/\.json$/i, ""),
        template: definition,
      });
    }, "Template imported");
    if (result) created(result);
  };
  const exportTemplate = async () => {
    if (!workspace) return;
    await perform(async () => {
      const payload = await api("/workspaces/" + workspace.id + "/template");
      const url = URL.createObjectURL(
        new Blob([JSON.stringify(payload, null, 2)], {
          type: "application/json",
        }),
      );
      const link = document.createElement("a");
      link.href = url;
      link.download =
        workspace.name.replace(/[^\w.-]+/g, "-") + "-template.json";
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    }, "Template exported");
  };
  const path = route.split("?")[0];
  const docsRoute = path === "/docs" || path.startsWith("/docs/");
  const activePath = docsRoute ? "/docs" : stages.find(({ url }) => url === path)?.url ?? "/data";
  const controls = (
    <div className="workspace-manager">
      {workspaces.length > 0 && (
        <div className="workspace-choices">
          {workspaces.map((w) => (
            <button key={w.id} type="button" data-kiln-action="select-workspace"
              data-kiln-entity="workspace" data-kiln-id={w.id} aria-label={w.name}
              onClick={() => choose(w)}>
              <FolderOpen size={16} />
              <span>{w.name}</span>
              <ActiveWorkspace selected={workspace?.id === w.id} />
            </button>
          ))}
        </div>
      )}
      <Form onSubmit={() => void (template ? importTemplate() : create())}>
        <Field
          label={template ? "Imported workspace name" : "New workspace name"}
        >
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            required={!template}
            maxLength={120}
            placeholder={
              template
                ? template.name.replace(/\.json$/i, "")
                : "Workspace name"
            }
          />
        </Field>
        {template && (
          <div className="template-file">
            <span>{template.name}</span>
            <button
              data-kiln-action="remove-template"
              className="icon-button"
              type="button"
              aria-label="Remove template"
              onClick={() => setTemplate(null)}
            >
              <X size={14} />
            </button>
          </div>
        )}
        <div className="actions">
          <Button type="submit" data-kiln-action="create-workspace"
            aria-label={template ? "Create from template" : "Create workspace"}
            disabled={busy || (!name.trim() && !template)}>
            <Plus size={14} />
            {template ? "Create from template" : "Create workspace"}
          </Button>
          <label className="file-control">
            <Upload size={14} />
            Import template
            <input
              aria-label="Import template"
              data-kiln-action="edit-import-template"
              type="file"
              accept=".json,application/json"
              onChange={(e) => {
                setTemplate(e.target.files?.[0] ?? null);
                e.target.value = "";
              }}
            />
          </label>
        </div>
      </Form>
      <div className="workspace-options">
        <Button aria-label="Load sample agency workspace" data-kiln-action="load-sample-agency-workspace" disabled={busy} onClick={() => void create(true)}>
          Load sample agency workspace <ArrowRight size={14} />
        </Button>
        {workspace && (
          <>
            <Button aria-label="Export template" data-kiln-action="export-template" onClick={() => void exportTemplate()} disabled={busy}>
              <Download size={14} />
              Export template
            </Button>
            <DeleteButton
              path={"/workspaces/" + workspace.id}
              name={workspace.name}
              onDeleted={() => {
                const remaining = workspaces.filter(
                  (w) => w.id !== workspace.id,
                );
                setWorkspaces(remaining);
                localStorage.removeItem("open-kiln-workspace");
                if (remaining[0]) choose(remaining[0]);
                else {
                  setWorkspace(null);
                  setChooser(false);
                  go("/data");
                }
              }}
            />
          </>
        )}
      </div>
      <EngineConnection
        apply={(origin, token) => {
          try {
            setSessionConnection(origin, token);
            setReady(true);
            void load();
          } catch (e) {
            setError(asError(e));
          }
        }}
      />
    </div>
  );
  const currentStage = workspace
    ? stages.find((stage) => stage.url === activePath)?.id ?? null
    : null;
  useWorkbenchHelper({
    stage: currentStage,
    workspaceId: workspace?.id ?? null,
    ready: ready && !loading,
    busy,
  }, go);
  const context = {
    workspace: workspace ?? { id: "", name: "", created_at: "" },
    version,
    busy,
    error,
    perform,
    navigate: go,
    inspect: (row: Row, title = "Record & lineage") =>
      setInspection({ row, title }),
  };
  return (
    <AppContext.Provider value={context}>
      <a aria-label="Skip to workspace" data-kiln-action="skip-to-workspace" href="#main" className="skip-link">
        Skip to workspace
      </a>
      {ready ? (
        <InstrumentBar
          key={workspace?.id ?? "empty"}
          active={workspace}
          path={activePath}
          chooseWorkspace={() => workspace ? setChooser(true) : go("/data")}
          settings={settings}
          openSettings={() => {
            setInspection(null);
            setSettings((v) => !v);
          }}
        />
      ) : <header className="instrument-bar"><Brand /><div className="instrument-controls"><DocsLink active={docsRoute} /></div></header>}
      {error && (!docsRoute || workspace) && <ErrorBanner error={error} onDismiss={() => setError(null)} />}
      {workspace || docsRoute ? (
        <div className="workspace-deck">
          <main id="main" data-kiln-stage={docsRoute ? "docs" : currentStage ?? undefined} key={(workspace?.id ?? "") + route}>
            {docsRoute ? (
              <Suspense fallback={<p role="status">Loading documentation…</p>}>
                <Docs slug={path.slice("/docs/".length).replace(/\/$/, "") || "quickstart"} />
              </Suspense>
            ) : activePath === "/lineage" ? (
              <Suspense fallback={<p role="status">Loading lineage…</p>}><Lineage /></Suspense>
            ) : activePath === "/ontology" ? (
              <OntologyPage />
            ) : activePath === "/workflows" ? (
              <Workflows />
            ) : activePath === "/apps" ? (
              <OperatorApps />
            ) : activePath === "/runs" ? (
              <Runs />
            ) : (
              <Ingest />
            )}
          </main>
          {settings && workspace && (
            <aside className="settings-dock" aria-label="AI provider settings">
              <button
                data-kiln-action="close-settings"
                autoFocus
                className="dock-close icon-button"
                onClick={() => setSettings(false)}
                aria-label="Close settings"
              >
                <X size={16} />
              </button>
              <Settings />
            </aside>
          )}
          {inspection && (
            <Inspector
              row={inspection.row}
              title={inspection.title}
              onClose={() => setInspection(null)}
            />
          )}
        </div>
      ) : (
        <main className="first-workspace" id="main">
          <h1>Workspaces</h1>
          {loading ? <ResourceState loading /> : controls}
        </main>
      )}
      {chooser && workspace && (
        <Dialog
          title="Workspaces"
          className="workspace-dialog"
          onClose={() => setChooser(false)}
        >
          {controls}
        </Dialog>
      )}
      {toast && (
        <div className="toast" role="status">
          {toast}
          <button
            data-kiln-action="dismiss-notification"
            className="icon-button"
            aria-label="Dismiss notification"
            onClick={() => setToast("")}
          >
            <X size={14} />
          </button>
        </div>
      )}
    </AppContext.Provider>
  );
}
