import { useLayoutEffect, useRef } from "react";

export const stages = [
  { id: "data", name: "Data", url: "/data" },
  { id: "ontology", name: "Ontology", url: "/ontology" },
  { id: "workflows", name: "Workflows", url: "/workflows" },
  { id: "apps", name: "Apps", url: "/apps" },
  { id: "runs", name: "Runs", url: "/runs" },
  { id: "lineage", name: "Lineage", url: "/lineage" },
] as const;

type Stage = typeof stages[number]["id"];
type WorkbenchState = Readonly<{
  stage: Stage | null;
  workspaceId: string | null;
  ready: boolean;
  busy: boolean;
}>;

export function createWorkbenchHelper(
  state: () => WorkbenchState,
  go: (path: string) => void,
) {
  const ids = Object.freeze(stages.map(({ id }) => id));
  return Object.freeze({
    getState() {
      const { stage, workspaceId, ready, busy } = state();
      return Object.freeze({ stage, workspaceId, ready, busy });
    },
    listStages: () => ids,
    navigate(stage: string): boolean {
      const destination = stages.find(({ id }) => id === stage);
      const current = state();
      if (!destination || !current.ready || !current.workspaceId) return false;
      go(destination.url);
      return true;
    },
  });
}

declare global {
  interface Window {
    readonly __OPEN_KILN__?: ReturnType<typeof createWorkbenchHelper>;
  }
}

export function useWorkbenchHelper(
  state: WorkbenchState,
  navigate: (path: string) => void,
) {
  const latest = useRef(state);
  useLayoutEffect(() => {
    latest.current = state;
  });
  useLayoutEffect(() => {
    const helper = createWorkbenchHelper(() => latest.current, navigate);
    Object.defineProperty(window, "__OPEN_KILN__", {
      configurable: true,
      value: helper,
    });
    return () => { Reflect.deleteProperty(window, "__OPEN_KILN__"); };
  }, [navigate]);
}
