import { useEffect, useState } from "react";
import { z } from "zod";

// Validate every API response at the UI boundary, including recorded evidence.
const str = z.string(),
  num = z.number(),
  flag = z.boolean(),
  texts = z.array(str);
const rows = z.array(z.array(z.union([str, num, flag, z.null()])));
export const grid = z.object({ columns: texts, rows });
export const sql = grid.extend({ sql: str, params: texts, ms: num, plan: str.optional() });
const product = z.object({
  key: str,
  entity: str,
  owner: str,
  columns: z.record(str, str),
  links: z.record(str, str).optional(),
  release: str,
  run: str,
  rows: num,
});
const metric = z.object({
  description: str,
  expression: str,
  model: str,
  owner: str,
  unit: str,
  inputs: texts,
  operator: str,
  aliases: texts.optional(),
});
const catalog = z.object({
  version: num,
  products: z.record(str, product),
  metrics: z.record(str, metric),
  models: z.record(
    str,
    z.object({ key: str, anchor: str, sources: texts, dimensions: texts, sql: str, latest: str.optional() }),
  ),
});
const proposal = z.object({ source: str, field: str, target: str, unmatched: num });
const table = z.object({
  rows: num,
  keys: texts,
  columns: z.record(str, z.object({ nulls: num, distinct: num, type: str })),
});
const overview = z.object({
  mode: str,
  live: flag,
  revision: str,
  catalog,
  examples: texts,
  incidents: z.array(z.object({ id: str, name: str, hint: str })),
  layers: texts,
  profile: z.object({
    views: z.record(str, z.object({ sources: texts, sql: str })),
    tables: z.record(str, table),
    proposals: z.array(proposal),
  }),
});
const report = z.object({ query: sql, sample: sql, definition: str, value: num, gap: num });
const triple = z.array(z.tuple([str, str, str]));
const check = z.object({ name: str, detail: str, passed: flag });
const controls = z.array(check);
const checks = z.object({
  id: str,
  controls,
  passed: flag,
  actual: sql,
  expected: sql,
  totals: z.record(str, num),
  sale: rows,
  ledger: rows,
  posting: rows,
  settled: rows,
});
const step = z.object({ tool: str, detail: str, code: str.optional() });
const bindings = z.array(z.record(str, str));
const graph = z.object({
  materialized: z.object({
    triples: num,
    buildMs: num,
    queryMs: num,
    bindings,
    variables: z.record(str, z.object({ table: str, column: str, predicate: str, template: str })),
  }),
  virtual: z.object({ id: str, sql: str, ms: num, bindings }),
  plan: str,
  events: z.record(str, num),
  sparql: str,
  live: flag,
  canRefresh: flag,
  metric: sql,
});
const outcome = grid.extend({ detail: str, net: num.nullable(), ledger: num });
const state = z.object({ moved: texts, phase: num, policy: str, change: str, approved: str });
const desk = z.object({
  state,
  phase: str,
  seq: num,
  healthy: flag,
  evidence: checks,
  markdown: str,
  consumers: z.array(
    z.object({
      name: str,
      legacy: z.array(num),
      target: z.array(num),
      route: str,
      current: z.array(num).nullable(),
    }),
  ),
  actions: z.array(z.object({ id: str, label: str, detail: str, role: str })),
  events: z.array(
    z.object({
      action: str,
      at: str,
      seq: num,
      role: str,
      team: str,
      digest: str,
      previous: str,
      evidence: str,
      state,
    }),
  ),
});
const lesson = z.object({
  title: str,
  page: str,
  concept: str,
  try: str,
  question: str,
  choices: texts,
  correct: num,
  reason: str,
});
export const api = {
  overview,
  checks,
  graph,
  desk,
  legacy: z.object({
    control: num,
    reports: z.object({ sales: report, merchandising: report, marketing: report, finance: report }),
  }),
  trace: z.object({ original: sql, refunds: sql, joined: sql, entries: sql, governed: sql }),
  product: z.object({
    name: str,
    product,
    files: z.record(str, str),
    tests: texts,
    fingerprint: str,
    layers: z.record(
      str,
      z.object({
        data: sql,
        checks: texts,
        parents: triple.optional(),
        committed: str.optional(),
        publication: str,
        dag: str.optional(),
      }),
    ),
    profile: table,
    proposals: z.array(proposal),
  }),
  metric: sql.extend({ modelSql: str, metric, sources: triple, revision: str }),
  impact: z.object({ rows: triple, sparql: str }),
  lineage: z.object({
    metric,
    triplesForMetric: z.array(z.tuple([str, str])),
    triples: num,
    sparql: str,
    rows: triple,
    mappings: z.record(str, str),
    shapes: str,
  }),
  ask: z.object({
    question: str,
    status: str,
    message: str,
    steps: z.array(step),
    intent: z.object({ metric: str, groups: texts, filters: z.record(str, str), operation: str }).optional(),
    answer: grid.nullish(),
    drivers: z.array(z.object({ metric: str, previous: num, current: num, effect: num })).optional(),
    evidence: z
      .object({
        id: str,
        revision: str,
        asOf: str,
        checks: controls,
        queryId: str,
        mode: str,
        scope: str,
        lineage: z.object({ rows: triple }),
      })
      .optional(),
  }),
  compare: z.object({
    question: str,
    control: num,
    runs: z.array(sql.extend({ name: str, value: num, passed: flag })),
    fixed: sql,
    buildMs: num,
    setup: str,
    steps: z.array(step),
  }),
  incident: z.object({
    id: str,
    layer: str,
    correct: flag,
    change: str,
    fix: str,
    before: outcome,
    after: outcome,
    repaired: flag,
    proof: str,
  }),
  history: z.object({ commands: z.array(z.object({ args: texts, ok: flag, ms: num })) }),
  guide: z.object({ lessons: z.array(lesson) }),
};
export type Action = keyof typeof api;
export type Reply<A extends Action> = z.infer<(typeof api)[A]>;
export type Overview = Reply<"overview">;
export type Grid = z.infer<typeof grid>;
export type Args = {
  name?: string;
  period?: string;
  group?: string;
  role?: string;
  filters?: Record<string, string>;
  refresh?: boolean;
  command?: string;
  team?: string;
  prediction?: string;
  question?: string;
  proof?: string;
  expected?: number;
};
const key = "meridian.learner";
export function learner() {
  const id = localStorage.getItem(key) ?? crypto.randomUUID();
  localStorage.setItem(key, id);
  return id;
}
export async function call<A extends Action>(action: A, args: Args = {}): Promise<Reply<A>> {
  const response = await fetch("/api/meridian", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ action, learner: learner(), ...args }),
  });
  if (!response.ok)
    throw new Error("The local server did not accept the request. Check server.py and reload.");
  const payload: unknown = await response.json();
  const failure = z.object({ error: str }).safeParse(payload);
  if (failure.success) throw new Error(failure.data.error);
  const parsed = api[action].safeParse(payload);
  if (!parsed.success)
    throw new Error(
      "Incomplete " + action + " response at " + (parsed.error.issues[0]?.path.join(".") ?? "root"),
    );
  return parsed.data as Reply<A>;
}

// Ignore a slow response after the learner has changed the selection.
export function useQuery<A extends Action>(action: A, args: Args = {}) {
  const key = JSON.stringify([action, args]);
  const [data, set] = useState<{ key: string; value?: Reply<A>; error?: string }>({ key: "" });
  useEffect(() => {
    let active = true;
    call(action, args)
      .then((value) => {
        if (active) set({ key, value });
      })
      .catch((error: unknown) => {
        if (active) set({ key, error: String(error) });
      });
    return () => {
      active = false;
    };
  }, [key]);
  return data.key === key ? data : { key };
}
