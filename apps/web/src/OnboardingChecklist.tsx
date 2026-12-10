import { useEffect, useState } from "react";
import { Check, X } from "lucide-react";
import { post } from "./api";
import { useApp } from "./ui";
import "./onboarding.css";

type ChecklistStatus = "started" | "dismissed" | null;

function workspacePreference(key: string): ChecklistStatus {
  try {
    const value = localStorage.getItem(key);
    return value === "started" || value === "dismissed" ? value : null;
  } catch {
    return null;
  }
}

function remember(key: string, value: string) {
  try {
    localStorage.setItem(key, value);
  } catch {
    // The checklist still works for the current session when storage is disabled.
  }
}

export function OnboardingChecklist({
  workspaceId,
  counts,
  openMcp,
}: {
  workspaceId: string;
  counts: {
    datasets: number;
    types: number;
    runs: number;
    views: number;
  } | null;
  openMcp: () => void;
}) {
  const { navigate, perform, busy } = useApp();
  const key = "open-kiln-checklist:" + workspaceId;
  const [status, setStatus] = useState(() => workspacePreference(key));
  const [operated, setOperated] = useState(
    () => workspacePreference(key + ":operated") === "started",
  );
  const newWorkspace =
    counts !== null &&
    (counts.datasets === 0 ||
      (counts.types === 0 && counts.runs === 0 && counts.views === 0));

  useEffect(() => {
    if (status === null && newWorkspace) {
      remember(key, "started");
      setStatus("started");
    }
  }, [key, status, newWorkspace]);

  useEffect(() => {
    function copied(event: Event) {
      if ((event as CustomEvent).detail?.workspaceId === workspaceId) {
        remember(key + ":operated", "started");
        setOperated(true);
      }
    }
    window.addEventListener("open-kiln:mcp-config-copied", copied);
    return () =>
      window.removeEventListener("open-kiln:mcp-config-copied", copied);
  }, [key, workspaceId]);

  if (
    !counts ||
    status === "dismissed" ||
    (!newWorkspace && status !== "started")
  )
    return null;

  const steps = [
    {
      title: "Load Data",
      done: counts.datasets > 0,
      actions: (
        <>
          <button
            aria-label="Upload files"
            type="button"
            data-kiln-action="onboarding-upload"
            onClick={() => navigate("/data?upload=1")}
          >
            Upload files
          </button>
          {counts.datasets === 0 && (
            <button
              aria-label="Load sample"
              type="button"
              data-kiln-action="onboarding-load-sample"
              disabled={busy}
              onClick={() =>
                void perform(
                  () =>
                    post(
                      "/workspaces/" +
                        encodeURIComponent(workspaceId) +
                        "/seed",
                    ),
                  "Sample data loaded",
                )
              }
            >
              Load sample
            </button>
          )}
        </>
      ),
    },
    {
      title: "Map Business Brain",
      done: counts.types > 0,
      actions: (
        <button
          aria-label="Map object type"
          type="button"
          data-kiln-action="onboarding-ontology"
          onClick={() => navigate("/ontology?create=type")}
        >
          Map object type
        </button>
      ),
    },
    {
      title: "Build & Run Workflow",
      done: counts.runs > 0,
      actions: (
        <button
          aria-label="Open workflows"
          type="button"
          data-kiln-action="onboarding-workflow"
          onClick={() => navigate("/workflows")}
        >
          Open workflows
        </button>
      ),
    },
    {
      title: "Operate or Connect",
      done: counts.views > 0 || operated,
      actions: (
        <>
          <button
            aria-label="Review queue"
            type="button"
            data-kiln-action="onboarding-review"
            onClick={() => {
              navigate("/apps?view=review");
              remember(key + ":operated", "started");
              setOperated(true);
            }}
          >
            Review queue
          </button>
          <button
            type="button"
            data-kiln-action="onboarding-mcp"
            aria-label="Open MCP configuration"
            onClick={openMcp}
          >
            MCP config
          </button>
        </>
      ),
    },
  ];

  return (
    <section className="operator-checklist" aria-label="Operator checklist">
      <header>
        <h2>Operator checklist</h2>
        <span aria-live="polite">
          {steps.filter((s) => s.done).length} of 4 complete
        </span>
        <button
          className="icon-button"
          type="button"
          aria-label="Dismiss operator checklist"
          data-kiln-action="dismiss-checklist"
          onClick={() => {
            remember(key, "dismissed");
            setStatus("dismissed");
          }}
        >
          <X size={14} />
        </button>
      </header>
      <ol>
        {steps.map((step, index) => (
          <li key={step.title} data-complete={step.done}>
            <strong>
              <span className="checklist-step" aria-hidden="true">
                {step.done ? <Check size={12} /> : index + 1}
              </span>
              {step.title}
              {step.done && <span className="checklist-sr"> (complete)</span>}
            </strong>
            <div className="checklist-actions">{step.actions}</div>
          </li>
        ))}
      </ol>
    </section>
  );
}
