import assert from "node:assert/strict";
import test from "node:test";
import { indexEdges, lineagePositions, reachable } from "../src/lineageGraph.ts";

test("impact traversal handles shared paths, disconnected resources and writes back to inputs", () => {
  const edges = [["bronze", "flow"], ["join", "flow"], ["flow", "silver"], ["silver", "app"]]
    .map(([source, target]) => ({ source, target }));
  const graph = { nodes: ["bronze", "join", "flow", "silver", "app", "isolated"].map(id => ({id})),
    edges, feedback_edges: [{source:"flow", target:"bronze"}] };
  const all = [...edges, ...graph.feedback_edges];
  assert.deepEqual([...reachable("silver", indexEdges(all, true))].sort(), ["bronze", "flow", "join"]);
  assert.deepEqual([...reachable("bronze", indexEdges(all))].sort(), ["app", "flow", "silver"]);
  assert.deepEqual([...reachable("isolated", indexEdges(all))], []);
  const position = lineagePositions(graph);
  for (const {source, target} of edges) assert.ok(position.get(target).x > position.get(source).x);
  assert.notDeepEqual(position.get("bronze"), position.get("join"));
});
