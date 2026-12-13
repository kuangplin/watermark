import Department from "./Department";
import React, { useState, useEffect } from "react";
import { createRoot } from "react-dom/client";
import {
  BookOpen,
  Check,
  ChevronDown,
  Layers,
  Lightbulb,
  MessageSquare,
  Play,
  Sparkles,
  Triangle,
  Waypoints,
  Download,
  ArrowRight,
} from "lucide-react";
import "@fontsource-variable/inter";
import "./style.css";
import Watermark from "./Watermark";
import Studio from "./Studio";

const tabs = [
  "Playground",
  "Knowledge graph",
  "Warehouse",
  "Evaluations",
  "Guide",
];
const steps = [
  "Interpret question",
  "Resolve concepts",
  "Build plan",
  "Execute SQL",
  "Verify results",
  "Explain answer",
];
const calls = [
  "interpret_question",
  "resolve_concepts",
  "build_analysis_plan",
  "execute_sql",
  "verify_results",
  "explain_answer",
];
const tips = [
  "The parser accepts a small grammar. It extracts filters and a comparison without letting question text become SQL.",
  "SPARQL finds certified aliases, ownership and allowed dimensions at startup. The planner looks up the matching binding below.",
  "The YAML contract supplies the aggregate and completed-line filter. The mock clock is December 12, 2026. Sunday starts each fiscal week.",
  "DuckDB executes the grouped query with bound parameters. The control query bypasses the calendar join to check for inflated totals.",
  "Both weeks must reconcile. Freshness uses a simulated ingestion watermark. The PROV-O activity records the inputs to this run.",
];
const examples = [
  "Why did online net sales decline last week?",
  "Store gross sales last week by region",
  "Net revenue last week by channel",
  "Online returns last week by weekday",
  "Discounts in east last week by shipping",
  "Line count last week",
  "Revenue recently",
  "Net sales last week by device",
  "Show customer email",
  "Online net sales last week",
];
async function api(path) {
  const r = await fetch("/api/" + path);
  if (!r.ok) throw Error("Local service unavailable");
  return r.json();
}
function Code({ data }) {
  return (
    <pre>{typeof data === "string" ? data : JSON.stringify(data, null, 2)}</pre>
  );
}
function Table({ cols, rows }) {
  return (
    <div className="scroll">
      <table>
        <thead>
          <tr>
            {cols.map((c) => (
              <th key={c}>{c}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              {r.map((x, j) => (
                <td key={j}>{x}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
function Note({ children }) {
  return (
    <aside>
      <Lightbulb size={27} />
      <div>{children}</div>
    </aside>
  );
}
function Result({ data }) {
  const { label, now, prior, groups, dimension, money } = data;
  const delta = now - prior,
    fmt = (x) => (money ? "$" : "") + x.toLocaleString("en-US");
  const entries = Object.entries(groups),
    peak = Math.max(...Object.values(groups).flat());
  const step = [
    1, 2, 2.5, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000, 2500, 5000,
    10000, 20000, 25000, 50000, 100000, 200000,
  ].find((n) => n * 7 >= peak);
  const [name, [a, b]] = entries
    .slice()
    .sort(([, x], [, y]) => Math.abs(y[0] - y[1]) - Math.abs(x[0] - x[1]))[0];
  return (
    <>
      <h2>
        {label}{" "}
        {delta
          ? (delta < 0 ? "fell " : "rose ") +
            ((Math.abs(delta) / prior) * 100).toFixed(1) +
            "%"
          : "held steady"}{" "}
        week over week.
      </h2>
      <div className="numbers">
        <strong>{fmt(now)}</strong>
        <div>
          <b className={delta < 0 ? "red" : "green"}>
            {delta !== 0 && (
              <Triangle
                fill="currentColor"
                size={16}
                style={{ transform: delta < 0 ? "rotate(180deg)" : "" }}
              />
            )}{" "}
            {fmt(Math.abs(delta))}
          </b>
          vs {fmt(prior)}
        </div>
      </div>
      <div className="chartTitle">
        <h3>
          {label.endsWith("net sales") ? "Sales" : label} by {dimension}
        </h3>
        <span>
          <i />
          Last week <i />
          Previous week
        </span>
      </div>
      <div className="chart">
        {entries.map(([n, vals]) => (
          <div className="pair" key={n}>
            <span>{n}</span>
            <div>
              {vals.map((v, i) => (
                <div
                  className="bar"
                  key={i}
                  style={{ width: (v / (7 * step)) * 100 + "%" }}
                >
                  <span>{fmt(v)}</span>
                </div>
              ))}
            </div>
          </div>
        ))}
        <div className="axis">
          {Array.from({ length: 8 }, (_, i) => (
            <span key={i}>{fmt(i * step)}</span>
          ))}
        </div>
      </div>
      <Note>
        <b>On causality</b>{" "}
        {a === b
          ? "All groups were flat."
          : name +
            " had the largest absolute change (" +
            (a > b ? "+" : "−") +
            fmt(Math.abs(a - b)) +
            ")."}{" "}
        These figures show where the change occurred. They cannot establish why.
      </Note>
    </>
  );
}
function Trace({ run }) {
  const [index, setIndex] = useState(5);
  const valid = run.state === "Verified",
    selected = run.steps[index];
  return (
    <div className="layout">
      <section>
        <header>
          <Layers />
          Execution trace<small>{run.steps.length}/6</small>
        </header>
        <div className="trace">
          {steps.map((s, i) => (
            <button
              key={s}
              disabled={!run.steps[i] && i !== 5}
              className={index === i ? "active" : ""}
              onClick={() => setIndex(i)}
            >
              <span>
                {run.steps[i] ? <Check size={16} strokeWidth={3} /> : i + 1}
              </span>
              <div>
                {s}
                <code>{calls[i]}()</code>
              </div>
            </button>
          ))}
        </div>
      </section>
      <section>
        <header>
          <MessageSquare />
          {index === 5 ? "Answer" : steps[index]}
          <small className={valid ? "" : "warn"}>
            {valid && <Check size={17} />}
            {run.state}
          </small>
        </header>
        <article>
          {index === 5 ? (
            valid ? (
              <Result data={selected} />
            ) : (
              <>
                <h2>{run.message}</h2>
                <p>
                  {run.stale
                    ? "The simulated watermark stops one day early. Inspect Verify results for the failed check."
                    : "Choose another example or open the Guide to review the supported questions."}
                </p>
              </>
            )
          ) : (
            <>
              <Note>{tips[index]}</Note>
              {Object.entries(selected).map(([k, v]) => (
                <React.Fragment key={k}>
                  <h4>{k.replaceAll("_", " ")}</h4>
                  <Code data={v} />
                </React.Fragment>
              ))}
              <button
                className="outline"
                onClick={() =>
                  setIndex(index + 1 < run.steps.length ? index + 1 : 5)
                }
              >
                Next step <ArrowRight size={16} />
              </button>
            </>
          )}
        </article>
      </section>
    </div>
  );
}
function Browser({ tab, res }) {
  const graph = tab === 1;
  const options = graph
    ? ["Triples", "SPARQL", "SHACL", "retail.ttl", "mapping.ttl", "shapes.ttl"]
    : ["fact_sales", "calendar", "customers", "metrics.yml", "seed.sql"];
  const [item, set] = useState(options[0]),
    [term, search] = useState("");
  const sample = res.samples[item];
  return (
    <>
      <h1>{tabs[tab]}</h1>
      <div className="options">
        {options.map((o) => (
          <button
            key={o}
            className={o === item ? "active" : ""}
            onClick={() => set(o)}
          >
            {o}
          </button>
        ))}
      </div>
      {item === "Triples" && (
        <>
          <p>
            Business metadata and a small mapped example. Search for order5001
            to compare recorded facts with OWL RL inferences.
          </p>
          <input
            className="filter"
            placeholder="Filter triples"
            value={term}
            onChange={(e) => search(e.target.value)}
          />
          <Table
            cols={["Subject", "Predicate", "Object", "Origin"]}
            rows={res.triples.filter((row) =>
              row.join(" ").toLowerCase().includes(term.toLowerCase()),
            )}
          />
        </>
      )}
      {item === "SPARQL" &&
        Object.entries(res.queries).map(([title, x]) => (
          <div key={title}>
            <h3>{title}</h3>
            <Code data={x.sparql} />
            <Code data={x.rows} />
          </div>
        ))}
      {item === "SHACL" && (
        <>
          <h3>After OWL inference</h3>
          <Code data={res.report} />
          <h3>After adding order5002 without a buyer to a copy</h3>
          <Code data={res.failure} />
        </>
      )}
      {sample && (
        <>
          <p>
            {sample.count.toLocaleString()} mock rows · Showing first{" "}
            {sample.rows.length}
          </p>
          <Table cols={sample.columns} rows={sample.rows} />
        </>
      )}
      {res.files[item] && <Code data={res.files[item]} />}
    </>
  );
}
function Tests({ open }) {
  const [rows, set] = useState([]);
  function refresh() {
    set([]);
    api("tests").then(set);
  }
  useEffect(refresh, []);
  return (
    <>
      <div className="title">
        <h1>Evaluations</h1>
        <button className="primary" onClick={refresh}>
          Run suite
        </button>
      </div>
      <h3>
        {rows.length
          ? rows.filter((r) => r.passed).length +
            " / " +
            rows.length +
            " passed"
          : "Running…"}
      </h3>
      <p>
        Each case checks answer status and both weekly totals when available.
        Select a question to replay it.
      </p>
      <Table
        cols={[
          "Question",
          "Expected",
          "Actual",
          "Expected totals",
          "Observed totals",
          "Result",
        ]}
        rows={rows.map((r) => [
          <button
            className="link"
            onClick={() => open(r.question, r.expected === "Qualified")}
          >
            {r.question}
            {r.expected === "Qualified" ? " (stale)" : ""}
          </button>,
          r.expected,
          r.actual,
          r.totals?.join(" / "),
          r.observed?.join(" / "),
          r.passed ? "Pass" : "Fail",
        ])}
      />
    </>
  );
}
function Guide({ res }) {
  return (
    <>
      <h1>Learning guide</h1>
      <div className="guide">
        <h3>1 · Follow a question</h3>
        <p>
          Run the first example. Select Interpret question, then Next step.
          Track “net sales” through its alias, metric IRI, YAML expression, SQL
          and evidence. The trace labels describe logical operations inside
          lab.py. This offline agent uses rules in place of a language model.
        </p>
        <h3>2 · Read the graph</h3>
        <p>
          In Knowledge graph, filter triples by NetSales. Follow :model to
          :SalesModel and prov:wasDerivedFrom to :fact_sales. Finance owns the
          definition. RetailEngineering owns the table. Compare the SPARQL
          lineage query with the YAML formula.
        </p>
        <h3>3 · Predict an inference</h3>
        <p>
          Look for :places in retail.ttl. Alice places order5001. OWL supplies
          the inverse :placedBy and RDFS supplies the superclass :Order. The
          mapping reads two mock customers from DuckDB. Check the SPARQL order
          query, then see why SHACL rejects the extra order without a buyer.
        </p>
        <h3>4 · Reconcile the decline</h3>
        <p>
          In Warehouse, inspect seed.sql. Each channel has 1,000 completed lines
          per category per week and one cancellation per category. Returns are
          booked to the sale date. Run online gross sales, discounts and returns
          separately. Can you reproduce the net change?
        </p>
        <details>
          <summary>Reveal calculation</summary>
          <p>
            Gross fell $39,000. Discounts fell $3,000 and returns rose $3,000.
            Those last two effects cancel. The categories contribute −$14,000,
            −$12,000 and −$13,000. Both views describe the same decline. Adding
            them together would double count it.
          </p>
        </details>
        <h3>5 · Test the guardrails</h3>
        <p>
          Try [online or store] + metric + [in east or in west] + last week +
          [by dimension]. Metrics include net sales, gross sales, returns,
          discounts and line count. Choose category, channel, region, weekday or
          shipping. Compare “Revenue recently” with “Net sales last week by
          device”. Select the stale example and inspect the failed check.
        </p>
        <h3>6 · Review the implementation</h3>
        {["lab.py", "evaluate.py"].map((k) => (
          <details key={k}>
            <summary>{k}</summary>
            <Code data={res.files[k]} />
          </details>
        ))}
      </div>
    </>
  );
}
function App() {
  const [tab, go] = useState(-1),
    [q, type] = useState(examples[0]),
    [run, set] = useState(),
    [res, load] = useState(),
    [err, error] = useState(""),
    [stale, setStale] = useState(false);
  async function open(question, flag = false, target = 0) {
    go(target);
    type(question);
    setStale(flag);
    error("");
    set(null);
    try {
      set(
        await api("run?" + new URLSearchParams({ q: question, stale: flag })),
      );
    } catch (e) {
      error(e.message);
    }
  }
  useEffect(() => {
    open(
      q,
      false,
      location.hash === "#department"
        ? -3
        : location.hash === "#watermark"
          ? -2
          : -1,
    );
    api("resources")
      .then(load)
      .catch((e) => error(e.message));
  }, []);
  if (tab === -3) return <Department back={() => go(-2)} />;
  if (tab === -2) return <Watermark back={() => go(-1)} />;
  return (
    <>
      {tab === -1 ? (
        <Studio
          {...{ q, type, run, err, go, examples, tabs, steps, stale, setStale }}
          execute={(x, s = false) => open(x, s, -1)}
        />
      ) : (
        <>
          <nav>
            <div>
              <button onClick={() => go(-1)}>
                <Waypoints /> Graph Lab
              </button>
              {tabs.map((name, i) => (
                <button
                  key={name}
                  className={
                    (tab === i ? "current " : "") + (i === 4 ? "outline" : "")
                  }
                  onClick={() => go(i)}
                >
                  {i === 4 && <BookOpen size={19} />}
                  {name}
                </button>
              ))}
              <span>
                <em />
                DuckDB local
              </span>
            </div>
          </nav>
          <main>
            {err && <p>{err}</p>}
            {tab === 0 ? (
              <>
                <div className="title">
                  <h1>Agent playground</h1>
                  <label>
                    Examples <ChevronDown size={19} />
                    <select
                      aria-label="Examples"
                      value=""
                      onChange={(e) =>
                        open(examples[e.target.value], +e.target.value === 9)
                      }
                    >
                      <option value="" disabled>
                        Examples
                      </option>
                      {examples.map((x, i) => (
                        <option value={i} key={x}>
                          {i === 9 ? "Simulate stale data" : x}
                        </option>
                      ))}
                    </select>
                  </label>
                </div>
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    open(q, stale);
                  }}
                >
                  <Sparkles fill="currentColor" />
                  <input
                    required
                    maxLength={300}
                    aria-label="Business question"
                    value={q}
                    onChange={(e) => {
                      type(e.target.value);
                      setStale(false);
                    }}
                  />
                  <button className="primary">
                    <Play size={20} fill="currentColor" />
                    Run analysis
                  </button>
                </form>
                {run && run.question === q && run.stale === stale && (
                  <>
                    <Trace run={run} />
                    <footer>
                      <span>
                        Mock retail data · {stale ? "Stale simulation · " : ""}
                        Fiscal weeks 48–49, 2026
                      </span>
                      <a
                        download="evidence.json"
                        href={
                          "data:application/json;charset=utf-8," +
                          encodeURIComponent(JSON.stringify(run, null, 2))
                        }
                      >
                        <Download size={16} />
                        Export evidence
                      </a>
                    </footer>
                  </>
                )}
              </>
            ) : tab === 3 ? (
              <Tests open={open} />
            ) : (
              res &&
              (tab === 4 ? (
                <Guide res={res} />
              ) : (
                <Browser tab={tab} key={tab} res={res} />
              ))
            )}
          </main>
        </>
      )}
    </>
  );
}
createRoot(document.getElementById("root")).render(<App />);
