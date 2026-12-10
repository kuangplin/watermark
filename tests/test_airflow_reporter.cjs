// Run with node --test tests/test_airflow_reporter.cjs.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const source = fs
  .readFileSync(
    path.join(__dirname, "../environment/plugins/reporter.js"),
    "utf8",
  )
  .replace("__CONSOLE_PORT__", '"58175"');

function embedded(origin) {
  const messages = [];
  let navigate;
  const location = { ancestorOrigins: [origin], pathname: "/dags" };
  const window = {
    parent: { postMessage: (data, target) => messages.push({ data, target }) },
    navigation: {
      addEventListener: (_, listener) => {
        navigate = listener;
      },
    },
    location,
  };
  const classes = new Set(["light"]);
  const root = {
    classList: {
      add: (k) => classes.add(k),
      remove: (k) => classes.delete(k),
      contains: (k) => classes.has(k),
    },
    style: {},
  };
  vm.runInNewContext(source, {
    window,
    URL,
    document: { referrer: "", documentElement: root },
    MutationObserver: class {
      observe() {}
    },
  });
  assert.equal(classes.has("dark"), origin === "http://127.0.0.1:58175");
  return {
    messages,
    visit(pathname) {
      location.pathname = pathname;
      navigate?.();
    },
  };
}

test("one message per selected run with an exact target origin and no extra route data", () => {
  const view = embedded("http://127.0.0.1:58175");
  view.visit("/dags/demo_raw/runs/scheduled__a%2Bb");
  view.visit("/dags/demo_raw/runs/scheduled__a%2Bb/tasks/raw/logs");
  view.visit("/dags");
  view.visit("/dags/demo_trusted/runs/watermark__b/tasks/trusted");
  assert.deepEqual(JSON.parse(JSON.stringify(view.messages)), [
    {
      target: "http://127.0.0.1:58175",
      data: {
        type: "watermark.airflow.run",
        dag_id: "demo_raw",
        run_id: "scheduled__a+b",
      },
    },
    {
      target: "http://127.0.0.1:58175",
      data: {
        type: "watermark.airflow.run",
        dag_id: "demo_trusted",
        run_id: "watermark__b",
      },
    },
  ]);
});

test("no report to another local port or an external embedder", () => {
  for (const origin of [
    "http://localhost:9999",
    "https://example.org",
    "http://127.0.0.1.example.org:58175",
  ]) {
    const view = embedded(origin);
    view.visit("/dags/demo_raw/runs/secret");
    assert.equal(view.messages.length, 0);
  }
});
