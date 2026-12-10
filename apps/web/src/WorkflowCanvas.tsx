import { useEffect, useMemo, useState } from "react";
import { Maximize, Minus, Plus } from "lucide-react";
import {
  Background,
  Controls,
  ControlButton,
  MarkerType,
  Position,
  ReactFlow,
  applyNodeChanges,
  useReactFlow,
  useStore,
} from "@xyflow/react";
import type { Connection, Node } from "@xyflow/react";
import type { WorkflowNode } from "./api";

type Point = { x: number; y: number };

export function CanvasControls() {
  const { zoomIn, zoomOut, fitView } = useReactFlow();
  const atMaximum = useStore((s) => s.transform[2] >= s.maxZoom);
  const atMinimum = useStore((s) => s.transform[2] <= s.minZoom);
  return (
    <Controls showInteractive={false} showZoom={false} showFitView={false}>
      <ControlButton title="Zoom In" aria-label="Zoom In" data-kiln-action="zoom-in"
        disabled={atMaximum} onClick={() => void zoomIn()}><Plus /></ControlButton>
      <ControlButton title="Zoom Out" aria-label="Zoom Out" data-kiln-action="zoom-out"
        disabled={atMinimum} onClick={() => void zoomOut()}><Minus /></ControlButton>
      <ControlButton title="Fit View" aria-label="Fit View" data-kiln-action="fit-view"
        onClick={() => void fitView()}><Maximize /></ControlButton>
    </Controls>
  );
}

export function autoPositions(nodes: WorkflowNode[]): Map<string, Point> {
  const depths = new Map<string, number>();
  const lanes = new Map<number, number>();
  const positions = new Map<string, Point>();
  for (const node of nodes) {
    const depth =
      1 + Math.max(0, ...node.inputs.map((id) => depths.get(id) ?? 0));
    const lane = lanes.get(depth) ?? 0;
    depths.set(node.id, depth);
    lanes.set(depth, lane + 1);
    positions.set(node.id, { x: depth * 240, y: lane * 108 });
  }
  return positions;
}

type Props = {
  nodes: WorkflowNode[];
  source: string;
  selected: string;
  onSelect: (id: string) => void;
  onMove: (id: string, point: Point) => void;
  onConnect: (connection: Connection) => void;
};

export function WorkflowCanvas({
  nodes,
  source,
  selected,
  onSelect,
  onMove,
  onConnect,
}: Props) {
  const layout = useMemo(() => autoPositions(nodes), [nodes]);
  const graph = useMemo<Node[]>(
    () => [
      {
        id: "__source",
        type: "input",
        position: { x: 0, y: 0 },
        sourcePosition: Position.Right,
        data: { label: source },
        ariaLabel: `Input dataset: ${source}`,
        className: "source-node",
        draggable: false,
      },
      ...nodes.map((n) => ({
        id: n.id,
        ariaLabel: `Configure ${n.label}`,
        domAttributes: {
          title: n.label,
          "data-kiln-action": "select-workflow-step",
          "data-kiln-entity": "workflow-step",
          "data-kiln-id": n.id,
        },
        position: n.position ?? layout.get(n.id)!,
        data: {
          label: (
            <>
              <span className="flow-type">{n.type.replaceAll("_", " ")}</span>
              <strong>{n.label}</strong>
            </>
          ),
        },
        selected: n.id === selected,
        targetPosition: Position.Left,
        sourcePosition: Position.Right,
      })),
    ],
    [nodes, source, selected, layout],
  );
  const [canvas, setCanvas] = useState(graph);
  useEffect(() => {
    setCanvas(graph);
  }, [graph]);
  const edges = useMemo(
    () =>
      nodes.flatMap((n) =>
        (n.inputs.length ? n.inputs : ["__source"]).map((id) => ({
          id: `${id}→${n.id}`,
          source: id,
          target: n.id,
          type: "smoothstep",
          markerEnd: { type: MarkerType.ArrowClosed },
          className: n.id === selected ? "active-edge" : "",
        })),
      ),
    [nodes, selected],
  );
  return (
    <div className="graph workflow-graph" aria-label="Workflow canvas">
      <ReactFlow
        nodes={canvas}
        edges={edges}
        onNodesChange={(changes) => {
          setCanvas((current) => applyNodeChanges(changes, current));
          for (const change of changes) {
            if (change.type === "select" && change.selected && change.id !== "__source" && change.id !== selected) {
              onSelect(change.id);
            }
          }
        }}
        onNodeClick={(_, node) => {
          if (node.id !== "__source") onSelect(node.id);
        }}
        onNodeDragStop={(_, node) => onMove(node.id, node.position)}
        onConnect={onConnect}
        nodesDraggable={true}
        fitView
        fitViewOptions={{ padding: 0.16, maxZoom: 1.1 }}
        deleteKeyCode={null}
        minZoom={0.15}
        proOptions={{ hideAttribution: true }}
      >
        <Background gap={18} size={1} color="#cccac1" />
        <CanvasControls />
      </ReactFlow>
    </div>
  );
}
