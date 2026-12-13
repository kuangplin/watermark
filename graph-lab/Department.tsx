import  { useState, useEffect } from "react";
import { ArrowLeft, Play, Network } from "lucide-react";
import { z } from "zod";

// Validate the saved trace and live response at the same network boundary.
const text = z.string();
const trace = z
  .object({
    queryId: text,
    lines: z.int().positive(),
    mapping: text,
    ontology: text,
    native: text,
    sparql: text,
    model: z.object({
      owner: text,
      week_start: text,
      as_of: text,
      entities: z.record(text, text),
      dimensions: z.record(text, text),
      metrics: z.record(text, z.tuple([text, text, text])),
    }),
    releases: z.record(text, z.object({ run: text, release: text, rows: z.int() })),
    bindings: z.array(z.record(text, text)).min(1),
    results: z.record(
      text,
      z.object({ sql: text, rows: z.array(z.tuple([text], z.number().nullable())).min(1) }),
    ),
  })
  .refine(
    ({ model, results }) =>
      model.metrics["Net sales"] &&
      results.Total &&
      results.Week &&
      Object.values(results).every((report) =>
        report.rows.every((row) => row.length === 1 + Object.keys(model.metrics).length),
      ),
    "Incomplete retail report",
  );

export default function Department({ back }: { back: () => void }) {
  const [data, set] = useState<z.infer<typeof trace> | null>(null),
    [dim, setDimension] = useState("Week"),
    [metric, setMetric] = useState("Net sales"),
    [tab, setTab] = useState("Metrics"),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  async function load(run = false) {
    setBusy(true);
    setError("");
    try {
      const r = await fetch(
        run ? "/api/watermark" : "/api/department",
        run
          ? {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ action: "department" }),
            }
          : {},
      );
      const x: unknown = await r.json();
      const failure = z.object({ error: text }).safeParse(x);
      if (failure.success) throw Error(failure.data.error);
      set(trace.parse(x));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }
  useEffect(() => {
    load();
  }, []);
  const metrics = data ? Object.keys(data.model.metrics) : [];
  // A row starts with its label. Remove that column once before indexing measures.
  const index = metrics.indexOf(metric);
  const contract = data?.model.metrics[metric];
  const rows =
    data?.results[dim]?.rows.map(([label, ...values]) => ({ label, value: values[index] })) ?? [];
  const [, ...totals] = data?.results.Total?.rows[0] ?? [];
  const peak = Math.max(...rows.map((row) => Math.abs(row.value ?? 0))) || 1;
  const fmt = (value: number | null | undefined) =>
    value == null
      ? "—"
      : value.toLocaleString("en-US", {
          style:
            contract?.[2] === "fraction" ? "percent" : contract?.[2] === "USD" ? "currency" : "decimal",
          currency: "USD",
          minimumFractionDigits: 0,
          maximumFractionDigits: 2,
        });
  const tabs: Record<string, string | null> = data
    ? {
        Metrics: null,
        "Virtual rows": null,
        SPARQL: data.sparql,
        "Ontop SQL": data.native,
        "Metric SQL": data.results[dim]?.sql ?? null,
        R2RML: data.mapping,
        Ontology: data.ontology,
        Contracts: JSON.stringify(data.model, null, 2),
        Releases: JSON.stringify(data.releases, null, 2),
      }
    : {};
  return (
    <div className="wm dept">
      <div className="wmhead">
        <button onClick={back}>
          <ArrowLeft size={16} />
          Watermark
        </button>
        <b>Department store</b>
        <button onClick={() => { location.hash = "meridian"; location.reload(); }}>Migration lab ↗</button>
        <span>DuckDB · Ontop</span>
        <button disabled={busy} onClick={() => load(true)}>
          <Play size={15} />
          {busy ? "Checking…" : "Run & verify"}
        </button>
      </div>
      <div className="wmContent">
        {error && <p role="alert">{error} · Any displayed data is the previous run.</p>}
        {data && contract && rows.length > 0 && (
          <>
            <div className="wmrow">
              <h1>Retail performance</h1>
              <small>Synthetic · Macy’s scenario</small>
            </div>
            <div className="wmrow">
              <label>
                Measure{" "}
                <select value={metric} onChange={(e) => setMetric(e.target.value)}>
                  {metrics.map((m) => (
                    <option key={m}>{m}</option>
                  ))}
                </select>
              </label>
              <label>
                Group by{" "}
                <select value={dim} onChange={(e) => setDimension(e.target.value)}>
                  {Object.keys(data.results).map((d) => (
                    <option key={d}>{d}</option>
                  ))}
                </select>
              </label>
              <span>
                {data.model.week_start} – {data.model.as_of} · Sale cohort
              </span>
            </div>
            <div className="wmrow wmTabs">
              {Object.keys(tabs).map((t) => (
                <button key={t} onClick={() => setTab(t)} className={tab === t ? "picked" : ""}>
                  {t}
                </button>
              ))}
            </div>
            {tab === "Metrics" ? (
              <div className="wmgrid">
                <div className="wmPanel">
                  <small>{metric} · all segments</small>
                  <h1>{fmt(totals[index])}</h1>
                  {rows.map(({ label, value }) => (
                    <div key={label} className="segment">
                      <div>
                        {label}
                        <strong>{fmt(value)}</strong>
                      </div>
                      <div
                        style={{
                          width: (100 * Math.abs(value ?? 0)) / peak + "%",
                        }}
                      />
                    </div>
                  ))}
                  <p>{contract.slice(0, 2).join(" · ")}</p>
                </div>
                <div className="wmPanel">
                  <h3>
                    <Network size={18} /> Sale line relationships
                  </h3>
                  {[
                    "Transaction → Customer · Store",
                    "Product → Category",
                    "Promotional event → Promotion · Event",
                    "Refunds → Group by sale line",
                  ].map((x) => (
                    <div className="rel" key={x}>
                      {x}
                    </div>
                  ))}
                  <p>
                    Refunds reduce the original sale week. Distinct counts and ratios are recalculated
                    for each group.
                  </p>
                </div>
              </div>
            ) : tab === "Virtual rows" ? (
              <div style={{ overflowX: "auto" }}>
                <table>
                  <thead>
                    <tr>
                      {Object.keys(data.bindings[0] ?? {}).map((k) => (
                        <th key={k}>{k}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {data.bindings.map((b, j) => (
                      <tr key={j}>
                        {Object.values(b).map((v, k) => (
                          <td key={k}>{v || "—"}</td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <>
                <h3>{tab}</h3>
                <pre>{tabs[tab]}</pre>
              </>
            )}
            <p>
              Last verified run · {data.bindings.length} virtual rows → {data.lines} lines ·{" "}
              {metrics.length} metrics reconciled · {data.queryId}
            </p>
          </>
        )}
      </div>
    </div>
  );
}
