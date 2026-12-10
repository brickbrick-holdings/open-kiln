export type Resource = {
  id: string;
  kind: string;
  entity_id: string;
  name: string;
  layer?: string;
  row_count?: number | null;
  last_run?: { id: string; status: string; at: string };
  revision_id?: string;
};
export type Dependency = { source: string; target: string; relation: string; revision_id?: string; run_id?: string };
export type LineageGraph = { nodes: Resource[]; edges: Dependency[]; feedback_edges: Dependency[] };

export function indexEdges(edges: Dependency[], reverse = false) {
  const index = new Map<string, Set<string>>();
  for (const edge of edges) {
    const from = reverse ? edge.target : edge.source;
    const to = reverse ? edge.source : edge.target;
    if (!index.has(from)) index.set(from, new Set());
    index.get(from)!.add(to);
  }
  return index;
}

export function reachable(id: string, index: Map<string, Set<string>>) {
  const visited = new Set([id]);
  const queue = [id];
  for (let i = 0; i < queue.length; i++) {
    for (const next of index.get(queue[i]) ?? []) {
      if (!visited.has(next)) { visited.add(next); queue.push(next); }
    }
  }
  visited.delete(id);
  return visited;
}

export function lineagePositions(graph: LineageGraph) {
  const outputs = indexEdges(graph.edges);
  const inputs = indexEdges(graph.edges, true);
  const pending = new Map(graph.nodes.map(n => [n.id, inputs.get(n.id)?.size ?? 0]));
  const depth = new Map<string, number>();
  const queue = graph.nodes.filter(n => !pending.get(n.id)).map(n => n.id);
  for (let i = 0; i < queue.length; i++) {
    const level = depth.get(queue[i]) ?? 0;
    for (const target of outputs.get(queue[i]) ?? []) {
      depth.set(target, Math.max(depth.get(target) ?? 0, level + 1));
      pending.set(target, pending.get(target)! - 1);
      if (!pending.get(target)) queue.push(target);
    }
  }
  const lanes = new Map<number, number>();
  const positions = new Map<string, { x: number; y: number }>();
  for (const node of graph.nodes) {
    const level = depth.get(node.id) ?? 0, lane = lanes.get(level) ?? 0;
    lanes.set(level, lane + 1);
    positions.set(node.id, { x: level * 238, y: lane * 110 });
  }
  return positions;
}
