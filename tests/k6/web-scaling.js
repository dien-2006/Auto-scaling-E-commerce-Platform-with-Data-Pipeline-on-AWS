import http from "k6/http";
import { check, fail, sleep } from "k6";

// Public HTTP only. No login, checkout, cookies/CSRF setup, inventory or SQL.
const base = (__ENV.BASE_URL || "").replace(/\/$/, "");
if (!/^https?:\/\/[^/?#@\s]+$/.test(base)) {
  throw new Error("BASE_URL must be an explicit HTTP(S) origin without credentials/path/query");
}
const profile = __ENV.PROFILE || "smoke";
const fastDemo = profile === "demo15" || profile === "demo50";
// Fixed demos share the timeline; demo50 uses half the load at every stage.
const demoRatio = profile === "demo50" ? 0.5 : 1;
const peak = fastDemo ? 100 * demoRatio : Number(__ENV.PEAK_VUS || 50);
const hold = fastDemo ? 90 : Number(__ENV.HOLD_SECONDS || 600);
if (!["smoke", "scale", "demo15", "demo50"].includes(profile) ||
    !Number.isInteger(peak) || peak < 1 || peak > 200 ||
    !Number.isInteger(hold) || hold < 60 || hold > 1200) {
  throw new Error("Use PROFILE=smoke|scale|demo15|demo50, PEAK_VUS=1..200, HOLD_SECONDS=60..1200");
}

export const options = {
  discardResponseBodies: true,
  teardownTimeout: fastDemo ? "5m30s" : "60s",
  scenarios: profile === "smoke" ? {
    browsing: { executor: "shared-iterations", vus: 1, iterations: 5, maxDuration: "60s" },
  } : {
    browsing: {
      executor: "ramping-vus",
      startVUs: 0,
      stages: fastDemo ? [
        { duration: "1m", target: 10 },      // 00:00–01:00: begin Flash Sale
        { duration: "1m", target: 20 },      // 01:00–02:00
        { duration: "1m", target: 30 },      // 02:00–03:00
        { duration: "1m", target: 40 },      // 03:00–04:00
        { duration: "30s", target: 50 },     // 04:00–04:30: first peak
        { duration: "1m30s", target: 50 },   // 04:30–06:00: observe HPA
        { duration: "30s", target: 100 },    // 06:00–06:30: second peak
        { duration: "30s", target: 100 },    // 06:30–07:00
        // 07:00: owner may trigger a worker failure manually in another terminal.
        // k6 only continues HTTP traffic; no EC2/Kubernetes mutation here.
        { duration: "1m", target: 100 },     // 07:00–08:00: sustain traffic
        { duration: "2m", target: 0 },       // 08:00–10:00: ramp down
        // k6 may finish the executor when no VUs remain. Observation is in teardown.
      ].map(stage => ({...stage, target: stage.target * demoRatio})) : [
        { duration: "30s", target: Math.min(5, peak) },
        { duration: "1m", target: Math.min(20, peak) },
        { duration: "2m", target: peak },
        { duration: `${hold}s`, target: peak },
        { duration: "1m", target: 0 },
      ],
      // Finish ramp-down at minute 10, without extending active iterations.
      gracefulRampDown: fastDemo ? "0s" : "30s",
      gracefulStop: "30s",
    },
  },
  thresholds: {
    checks: ["rate>0.99"],
    http_req_failed: ["rate<0.05"],
    http_req_duration: ["p(95)<5000"],
  },
};

const params = { timeout: "15s", redirects: 0 };

function validCatalog(response) {
  if (response.status !== 200) return false;
  try {
    return Array.isArray(response.json("items"));
  } catch (_) {
    return false;
  }
}

export function setup() {
  const live = http.get(`${base}/health/live`, {
    ...params, tags: { name: "frontend_liveness", phase: "preflight" },
  });
  if (live.status !== 200) fail(`Frontend preflight failed: HTTP ${live.status}`);
  const catalog = http.get(`${base}/api/v1/products?page_size=12`, {
    ...params, responseType: "text", tags: { name: "catalog", phase: "preflight" },
  });
  if (!validCatalog(catalog)) fail(`Catalog preflight failed: HTTP ${catalog.status}; no load started`);
  console.log(`Profile=${profile}; peak=${profile === "smoke" ? 1 : peak} VUs; target=${base}`);
  if (fastDemo) console.log(`Demo timeline starts with the browsing scenario after setup. At elapsed 07:00, worker failure is MANUAL; k6 keeps ${peak} VUs until 08:00. No worker is stopped by this script.`);
}

export default function () {
  const page = http.get(`${base}/`, { ...params, tags: { name: "homepage" } });
  check(page, { "homepage HTTP 200": (response) => response.status === 200 });
  const number = (__ITER % 4) + 1;
  const catalog = http.get(`${base}/api/v1/products?page=${number}&page_size=12`, {
    ...params, responseType: "text", tags: { name: "catalog" },
  });
  check(catalog, { "public catalog HTTP 200 with items": validCatalog });
  sleep(0.5);
}

export function teardown() {
  if (!fastDemo) return;
  console.log("Load finished. Observing recovery for 5 minutes; no HTTP requests or worker changes in this phase.");
  for (let remaining = 5; remaining > 0; remaining -= 1) {
    console.log(`Observation: ${remaining} minute(s) remaining. Watch HPA, Pod readiness and workers in Grafana.`);
    sleep(60);
  }
  console.log("Observation finished. Review the k6 thresholds and Grafana timeline.");
}
