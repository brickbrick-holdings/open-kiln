import assert from "node:assert/strict";
import test from "node:test";
import { createWorkbenchHelper } from "../src/workbenchNavigation.ts";

test("the browser helper exposes immutable, current navigation state", () => {
  let state = { ready: true, busy: false, stage: "data", workspaceId: "example", privateValue: "fixture" };
  const helper = createWorkbenchHelper(() => state, () => {});
  const first = helper.getState();
  assert.deepEqual(first, { ready: true, busy: false, stage: "data", workspaceId: "example" });
  assert.ok(Object.isFrozen(helper));
  assert.ok(Object.isFrozen(first));
  assert.ok(Object.isFrozen(helper.listStages()));
  state = { ...state, stage: "runs", busy: true };
  assert.equal(first.stage, "data");
  assert.equal(helper.getState().stage, "runs");
  assert.equal(helper.getState().busy, true);
});

test("only known stages can open in a ready workspace", () => {
  const paths = [];
  const state = { ready: false, busy: false, stage: null, workspaceId: null };
  const helper = createWorkbenchHelper(() => state, (path) => paths.push(path));
  assert.equal(helper.navigate("data"), false);
  state.ready = true;
  assert.equal(helper.navigate("data"), false);
  state.workspaceId = "example";
  for (const input of ["", "/outside", "https://example.org", "toString", null]) {
    assert.equal(helper.navigate(input), false);
  }
  assert.deepEqual(paths, []);
  const ids = ["data", "ontology", "workflows", "apps", "runs", "lineage"];
  assert.deepEqual(helper.listStages(), ids);
  for (const id of ids) assert.equal(helper.navigate(id), true);
  assert.deepEqual(paths, ids.map((id) => "/" + id));
});
