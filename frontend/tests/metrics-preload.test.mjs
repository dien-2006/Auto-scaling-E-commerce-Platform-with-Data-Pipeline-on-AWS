import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const source = readFileSync(new URL("../observability/preload.cjs", import.meta.url), "utf8");

function load(env) {
  const listens = [];
  const errors = [];
  const server = {
    on() {},
    listen(...args) { listens.push(args); },
    unref() {},
  };
  vm.runInNewContext(source, {
    process: { env },
    console: { error: (message) => errors.push(message) },
    require(name) {
      if (name === "node:worker_threads") return { isMainThread: true };
      return { createRegistry: () => ({}), createMetricsServer: () => server, installObserver() {} };
    },
  });
  return { listens, errors };
}

test("Kubernetes Service port injection cannot disable frontend metrics", () => {
  const result = load({ COCO_FRONTEND_METRICS_PORT: "tcp://10.1.2.3:9091", PORT: "3000" });
  assert.deepEqual(result.listens, [[9091, "0.0.0.0"]]);
  assert.deepEqual(result.errors, []);
});

test("dedicated listen setting supports custom ports and rejects invalid/app ports", () => {
  assert.deepEqual(load({ COCO_FRONTEND_METRICS_LISTEN_PORT: "9191" }).listens,
    [[9191, "0.0.0.0"]]);
  for (const value of ["tcp://host:9091", "3000", "80", "65536", "9091.5"]) {
    const result = load({ COCO_FRONTEND_METRICS_LISTEN_PORT: value, PORT: "3000" });
    assert.deepEqual(result.listens, []);
    assert.equal(result.errors.length, 1);
  }
});
