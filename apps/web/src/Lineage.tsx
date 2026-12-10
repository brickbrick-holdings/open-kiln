import { useMemo, useState } from "react";
import { Background, Handle, MarkerType, Position, ReactFlow } from "@xyflow/react";
import { Cable, Database, GitBranch, Layers, Link2, Monitor, Network } from "lucide-react";
import { CanvasControls } from "./WorkflowCanvas";
import { Button, Empty, Field, Heading, ResourceState, useApp, useResource } from "./ui";
import { indexEdges, lineagePositions, reachable } from "./lineageGraph";
import type { LineageGraph, Resource } from "./lineageGraph";
import "./lineage.css";

const kinds: Record<string, [string, typeof Database]> = {
  source: ["Source", Cable], dataset: ["Dataset", Database], workflow: ["Workflow", GitBranch],
  object_type: ["Object type", Layers], link_type: ["Link type", Link2], view: ["Operator app", Monitor],
  mcp_endpoint: ["MCP endpoint", Network],
};
type Card = { item: Resource; state: string; select: (id: string) => void };
const formatCount = (n: number) => n.toLocaleString();

function ResourceCard({ data }: { data: Card }) {
  const { item, state, select } = data;
  const [kind, Icon] = kinds[item.kind];
  return <>
    <Handle type="target" position={Position.Left} isConnectable={false} />
    <button type="button" className={`lineage-card ${state}`} data-kiln-entity={item.kind}
      data-kiln-id={item.entity_id} data-kiln-action="inspect-lineage" aria-pressed={state === "selected"}
      aria-label={`Inspect ${kind} ${item.name}`} onClick={() => select(item.id)}>
      <span><Icon size={14} /> {item.layer ?? kind}</span><strong>{item.name}</strong>
      {item.row_count != null && <small>{formatCount(item.row_count)} rows</small>}
      {item.last_run && item.row_count == null && <small>Run {item.last_run.status}</small>}
    </button>
    <Handle type="source" position={Position.Right} isConnectable={false} />
  </>;
}
const nodeTypes = { resource: ResourceCard };

function Graph({ graph }: { graph: LineageGraph }) {
  const { navigate } = useApp();
  const [selection, setSelection] = useState("");
  const byId = useMemo(() => new Map(graph.nodes.map(n => [n.id, n])), [graph.nodes]);
  const item = byId.get(selection) ?? graph.nodes.find(n => n.kind === "dataset") ?? graph.nodes[0];
  const layout = useMemo(() => lineagePositions(graph), [graph]);
  const allEdges = useMemo(() => [...graph.edges, ...graph.feedback_edges], [graph]);
  const indexes = useMemo(() => [indexEdges(allEdges, true), indexEdges(allEdges)], [allEdges]);
  const upstream = reachable(item.id, indexes[0]), downstream = reachable(item.id, indexes[1]);
  const upstreamNodes = graph.nodes.filter(n => upstream.has(n.id));
  const downstreamNodes = graph.nodes.filter(n => downstream.has(n.id));
  const nodeState = (id: string) => id === item.id ? "selected" : upstream.has(id) && downstream.has(id) ? "feedback"
    : downstream.has(id) ? "downstream" : upstream.has(id) ? "upstream" : "unrelated";
  const nodes = graph.nodes.map(n => ({
    id: n.id, type: "resource", position: layout.get(n.id)!,
    data: { item: n, state: nodeState(n.id), select: setSelection },
  }));
  const edges = allEdges.map((e, index) => {
    const direct = e.source === item.id || e.target === item.id;
    const active = direct || (upstream.has(e.source) && upstream.has(e.target)) || (downstream.has(e.source) && downstream.has(e.target));
    const color = !active ? "#d5d5cd" : downstream.has(e.target) ? "#ac472d" : "#547262";
    return { ...e, id: JSON.stringify([e.source, e.target, e.relation]), type: "smoothstep",
      style: { stroke: color, strokeWidth: direct ? 2.25 : 1.3, strokeDasharray: index >= graph.edges.length ? "5 3" : undefined },
      markerEnd: { type: MarkerType.ArrowClosed, color }, ariaLabel: e.relation };
  });

  function resourceList(title: string, resources: Resource[]) {
    return <section><h3>{title} <small>{resources.length}</small></h3>
      {resources.length ? <ul>{resources.map(n => <li key={n.id}><button type="button"
        data-kiln-action="inspect-related-resource" aria-label={`Inspect ${n.name}`} onClick={() => setSelection(n.id)}>
        <span>{n.name}</span><small>{kinds[n.kind][0]}</small>
      </button></li>)}</ul> : <p>None</p>}</section>;
  }

  return <div className="lineage-workspace">
    <div className="lineage-map">
      <div className="lineage-key" aria-label="Graph legend"><span>Upstream provenance</span><span>Downstream impact</span>
        {graph.feedback_edges.length > 0 && <span className="feedback-key">Feedback dependency</span>}</div>
      <ReactFlow nodes={nodes} edges={edges} nodeTypes={nodeTypes} nodesDraggable={false}
        nodesConnectable={false} nodesFocusable={false} edgesFocusable={false} elementsSelectable={false}
        minZoom={0.08} fitView fitViewOptions={{ padding: 0.12, maxZoom: 1.05 }} proOptions={{ hideAttribution: true }}>
        <Background gap={20} size={1} color="#cccac1" /><CanvasControls />
      </ReactFlow>
    </div>
    <aside className="lineage-details" aria-label="Lineage inspector" data-kiln-entity="lineage-inspector">
      <Field label="Inspect resource"><select value={item.id} data-kiln-action="select-lineage-resource"
        onChange={e => setSelection(e.target.value)}>{graph.nodes.map(n => <option key={n.id} value={n.id}>
          {kinds[n.kind][0]} · {n.name}
        </option>)}</select></Field>
      <h2>{item.name}</h2>
      <dl><div><dt>Resource</dt><dd>{kinds[item.kind][0]}{item.layer && ` · ${item.layer}`}</dd></div>
        {item.row_count != null && <div><dt>Rows</dt><dd>{formatCount(item.row_count)}</dd></div>}
        {item.last_run ? <div><dt>Latest run</dt><dd><button type="button" data-kiln-action="open-lineage-run"
          aria-label="Open latest run" onClick={() => navigate("/runs?run=" + encodeURIComponent(item.last_run!.id))}>
          {item.last_run.status}</button></dd></div> : item.kind === "workflow" && <div><dt>Latest run</dt><dd>No runs yet</dd></div>}
      </dl>
      {resourceList("Affected apps and workflows", downstreamNodes.filter(n => n.kind === "workflow" || n.kind === "view"))}
      {resourceList("Upstream provenance", upstreamNodes)}
      {resourceList("Downstream impact", downstreamNodes)}
      <section><h3>Direct connections</h3><ul>{allEdges.filter(e => e.source === item.id || e.target === item.id).map(e => {
        const source = byId.get(e.source)!, target = byId.get(e.target)!;
        return <li key={JSON.stringify([e.source,e.target,e.relation])} className="lineage-evidence">
          {source.name} → {target.name}<small>{e.relation}{e.revision_id && ` · revision ${e.revision_id.slice(0, 12)}`}</small>
        </li>;
      })}</ul></section>
    </aside>
  </div>;
}

export default function Lineage() {
  const { workspace, navigate } = useApp();
  const graph = useResource<LineageGraph>(`/workspaces/${encodeURIComponent(workspace.id)}/lineage`);
  return <><Heading title="Lineage" />
    <ResourceState loading={graph.loading} error={graph.error} retry={graph.reload} />
    {graph.data && (graph.data.nodes.some(n => n.kind !== "mcp_endpoint")
      ? <Graph graph={graph.data} /> : <Empty title="No data lineage yet" action={<Button
        aria-label="Open Data" data-kiln-action="open-lineage-data" onClick={() => navigate("/data")}>Open Data</Button>}>
        Import a dataset or connect a source to trace its dependencies.</Empty>)}
  </>;
}
