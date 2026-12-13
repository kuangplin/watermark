import React, { useState, useEffect } from "react";
import {
  Waypoints,
  ArrowLeft,
  RefreshCw,
  GitBranch,
  Boxes,
  Database,
  Play,
  Table2,
  Network,
  FileCode,
  ShieldCheck,
  History,
  ChevronsRight,
  SquareTerminal,
  Workflow,
  ArrowDown,
  BookOpen,
} from "lucide-react";
import "./watermark.css";
const views = [
  ["Graph", Network],
  ["Ontology", Boxes],
  ["Mapping", FileCode],
  ["Metric studio", SquareTerminal],
  ["Query", Database],
  ["Lineage", GitBranch],
  ["Verification", ShieldCheck],
  ["History", History],
  ["Tool replay", Workflow],
];
const title = (x) =>
  x.replaceAll("_", " ").replace(/^./, (c) => c.toUpperCase());
const compact = (x) =>
  String(x)
    .replace("<https://watermark.example/", "")
    .replace(">", "")
    .replace("wm:", "");
const short = (x) => x?.slice(0, 10);
function Dump({ data }) {
  return (
    <pre>{typeof data === "string" ? data : JSON.stringify(data, null, 2)}</pre>
  );
}
function Rows({ cols, rows }) {
  return (
    <div className="scroll">
      <table>
        <thead>
          <tr>
            {cols.map((x) => (
              <th key={x}>{x}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              {r.map((v, k) => (
                <td key={k}>{v == null ? "null" : String(v)}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
async function call(action, name = "", params = {}) {
  const res = await fetch("/api/watermark", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ action, name, ...params }),
  });
  if (!res.ok) throw Error("Cannot reach the local Watermark bridge.");
  const r = await res.json();
  if (r.error) throw Error(r.error);
  return r;
}
function Graph({ data, name, choose, view }) {
  const entries = Object.entries(data.products),
    chosen = data.products[name],
    [concept, focus] = useState("");
  const concepts = (p) =>
    p.spec.dimensions.map(
      (d) => p.spec.concepts?.[d] || p.spec.source + "." + d,
    );
  const dimensions = [...new Set(entries.flatMap(([, p]) => concepts(p)))];
  const width = Math.max(660, entries.length * 220, dimensions.length * 185);
  const loc = (i, n) => ((i + 0.5) * width) / n;
  return (
    <div className="wmgrid">
      <div className="map">
        <div className="mapTop">
          <Network size={18} /> Shared concepts{" "}
          <span>{data.shared.length} connections</span>
        </div>
        <svg
          viewBox={"0 0 " + width + " 394"}
          style={{ minWidth: width > 660 ? width : undefined }}
          aria-label="Product relationships"
        >
          {entries.map(([key, p], i) =>
            dimensions.map(
              (d, j) =>
                concepts(p).includes(d) && (
                  <path
                    key={key + d}
                    d={
                      "M" +
                      loc(i, entries.length) +
                      " 129 C" +
                      loc(i, entries.length) +
                      " 210 " +
                      loc(j, dimensions.length) +
                      " 192 " +
                      loc(j, dimensions.length) +
                      " 263"
                    }
                    fill="none"
                    stroke={
                      (concept ? d === concept : key === name)
                        ? "#0768e9"
                        : "#bdcce4"
                    }
                    strokeWidth={2.5}
                  />
                ),
            ),
          )}
          {entries.map(([key, p], i) => (
            <g
              key={key}
              transform={"translate(" + loc(i, entries.length) + ",90)"}
              role="button"
              aria-label={p.spec.metric}
              onClick={() => {
                choose(key);
                focus("");
              }}
            >
              <rect
                x="-94"
                y="-40"
                width="188"
                height="80"
                rx="10"
                fill={key === name ? "#eaf4ff" : "white"}
                stroke={key === name ? "#0865e6" : "#afc5e4"}
                strokeWidth={key === name ? 2.5 : 1.3}
              />
              <text y="-7">{title(p.spec.metric)}</text>
              <text className="sub" y="17">
                {key}
              </text>
            </g>
          ))}
          {dimensions.map((d, i) => (
            <g
              transform={"translate(" + loc(i, dimensions.length) + ",293)"}
              key={d}
              onClick={() => focus(concept === d ? "" : d)}
            >
              <rect
                x="-75"
                y="-30"
                width="150"
                height="60"
                rx="10"
                stroke="#0c9b85"
                strokeWidth={d === concept ? 3 : 1}
                fill="#e3fbf6"
              />
              <text y="6">{title(d)}</text>
            </g>
          ))}
        </svg>
        <div className="mapFoot">
          {concept
            ? "Grouped by " +
              concept +
              " · " +
              entries
                .filter(([, p]) => concepts(p).includes(concept))
                .map(([, p]) => p.spec.source)
                .join(", ")
            : "Select a metric or dimension to inspect its connections."}
        </div>
      </div>
      <div className="info">
        <h3>{title(chosen.spec.metric)}</h3>
        {Object.entries({
          Owner: chosen.spec.owner,
          Source: chosen.spec.source,
          Grain: chosen.spec.dimensions.join(" × "),
          Calculation: "SUM(" + chosen.spec.column + ")",
          Snapshot: short(chosen.run),
          Tracking: chosen.follow ? "Automatic" : "Pinned",
        }).map(([k, v]) => (
          <div className="pairing" key={k}>
            {k}
            <b>{v}</b>
          </div>
        ))}
        <p>
          Shared dimensions support discovery. Check grain and reporting periods
          before combining products.
        </p>
        <button className="blue" onClick={() => view(4)}>
          Query metric <ChevronsRight size={17} />
        </button>
      </div>
    </div>
  );
}
function Panel({ data, name, page, reload }) {
  const p = data.products[name],
    spec = p.spec;
  const [filter, F] = useState(""),
    [group, G] = useState(spec.dimensions[0]),
    [text, T] = useState(JSON.stringify(spec, null, 2)),
    [error, E] = useState(""),
    [running, R] = useState(false),
    [output, O] = useState(null),
    [trace, S] = useState([]),
    [step, I] = useState(0);
  const [status, U] = useState("all");
  async function run(action, params = {}) {
    R(true);
    E("");
    O(null);
    S([]);
    I(0);
    try {
      const steps = [];
      for (const tool of action === "trace"
        ? ["discover", "explain", "query", "impact"]
        : [action]) {
        const receipt = await call(
          tool,
          name,
          tool === "query"
            ? { metric: spec.metric, group, condition: filter }
            : params,
        );
        const d = receipt.data;
        if (
          (d.run && d.run !== p.run) ||
          (d.graph_revision && d.graph_revision !== data.revision) ||
          (tool === "impact" && d.revision !== data.revision)
        )
          throw Error(
            "The publication changed. Refresh the catalog and retry.",
          );
        steps.push(receipt);
      }
      S(steps);
      O(steps.at(-1));
    } catch (e) {
      E(e.message);
    } finally {
      R(false);
    }
  }
  const button = (label, action, params) => (
    <button
      className="blue"
      disabled={running}
      onClick={() => run(action, params)}
    >
      <Play size={14} />
      {running ? "Running…" : label}
    </button>
  );
  const out = output?.data;
  return (
    <div className="wmPanel">
      <h3>
        {views[page][0]} · {title(spec.metric)}
      </h3>
      {page === 1 && (
        <>
          <div className="wmrow">
            <input
              placeholder="Filter all triples"
              value={filter}
              onChange={(e) => F(e.target.value)}
            />
            <select
              aria-label="Origin"
              value={status}
              onChange={(e) => U(e.target.value)}
            >
              {["all", "recorded", "inferred"].map((k) => (
                <option key={k}>{k}</option>
              ))}
            </select>
            {button("Run SPARQL", "discover")}
          </div>
          {out && (
            <Rows
              cols={["Metric IRI", "Owner", "Dimension"]}
              rows={out.metrics}
            />
          )}
          <Rows
            cols={["Subject", "Predicate", "Object", "Origin"]}
            rows={data.triples
              .filter(
                (r) =>
                  (status === "all" || r[3] === status) &&
                  r.join(" ").toLowerCase().includes(filter.toLowerCase()),
              )
              .map((r) => r.map(compact))}
          />
        </>
      )}
      {page === 2 && (
        <>
          <p>
            R2RML maps the confirmed report to virtual rows. Ontop reads up to
            100 through DuckDB JDBC.
          </p>
          {button("Run Ontop", "ontop")}
          {out && <Dump data={out.csv} />}
          <Dump data={p.artifacts["mapping.ttl"]} />
          <h4>Metric metadata</h4>
          <Dump data={p.artifacts["metadata.ttl"]} />
        </>
      )}
      {page === 3 && (
        <>
          <p>
            Edit this copy of the contract and run its fixture cases. Preview
            does not activate or save changes. Export the draft for review
            before deploying it.
          </p>
          <textarea
            aria-label="Metric contract"
            value={text}
            onChange={(e) => {
              T(e.target.value);
              O(null);
              E("");
            }}
          />
          <div className="wmrow">
            {button("Test draft", "preview", { draft: text })}
            <a
              download="product.yaml"
              href={
                "data:application/yaml;charset=utf-8," +
                encodeURIComponent(text)
              }
            >
              Export draft
            </a>
          </div>
          {out && (
            <Dump
              data={{
                passed: out.checks,
                breakingFields: out.breaking,
                definitionHash: out.revision,
              }}
            />
          )}
        </>
      )}
      {page === 4 && (
        <>
          <p>
            Choose a grouping and an optional equality filter. Watermark
            compiles the SQL and checks the current publication.
          </p>
          <div className="wmrow">
            <select
              aria-label="Group by"
              value={group}
              onChange={(e) => {
                G(e.target.value);
                O(null);
              }}
            >
              <option value="">Total</option>
              {[...spec.dimensions, spec.dimensions.join(",")].map((v) => (
                <option key={v}>{v}</option>
              ))}
            </select>
            <input
              aria-label="Filter"
              value={filter}
              placeholder="product=kettle"
              onChange={(e) => {
                F(e.target.value);
                O(null);
              }}
            />
            {button("Run query", "query")}
          </div>
          {out && (
            <>
              <Rows cols={out.columns} rows={out.rows} />
              <h4>Generated SQL</h4>
              <Dump data={out.sql} />
              <Dump
                data={{
                  parameters: out.parameters,
                  run: out.run,
                  release: out.release_id,
                  graph: out.graph_revision,
                }}
              />
            </>
          )}
        </>
      )}
      {page === 5 && (
        <>
          <p>
            The graph infers downstream impact through the physical and semantic
            layers.
          </p>
          {button("Trace impact", "impact")}
          {out && <Dump data={out} />}
          <h4>
            Source · {spec.source} · {p.physical_owner}
          </h4>
          {Object.entries(p.transforms).map(([stage, sql]) => (
            <div key={stage}>
              <h4>{title(stage)}</h4>
              <Dump data={sql} />
            </div>
          ))}
          <h4>Published metric · {spec.metric}</h4>
          <Dump data={p.run} />
        </>
      )}
      {page === 6 && (
        <>
          <p>
            {p.checks} example cases passed at activation. Publication check —{" "}
            {p.status}. The fixture has its own expected answers.
          </p>
          {button("Recheck examples", "preview", { draft: text })}
          {out && <p>{out.checks} passed</p>}
          <Dump data={spec.examples} />
          <h4>Physical checks</h4>
          <Dump data={p.physical_checks} />
          <h4>SHACL rules</h4>
          <Dump data={p.artifacts["shapes.ttl"]} />
        </>
      )}
      {page === 7 && (
        <>
          <p>
            Each activation records the physical run and semantic graph
            revision. Rollback revalidates a previous definition against the
            current report.
          </p>
          {p.history.map((e) => (
            <details key={e.revision}>
              <summary>
                {title(e.reason)} · {new Date(e.at).toLocaleString()} ·{" "}
                {short(e.revision)}
              </summary>
              <Dump data={e} />
            </details>
          ))}
        </>
      )}
      {page === 8 && (
        <>
          <p>
            Run the tools against the selected product, then step through the
            captured responses. Times include CLI startup.
          </p>
          {button("Run sequence", "trace")}
          {trace.length > 0 && (
            <>
              <div className="wmrow">
                {trace.map((r, i) => (
                  <button
                    key={i}
                    className={step === i ? "picked" : ""}
                    onClick={() => I(i)}
                  >
                    {i + 1}. {title(r.command[1])} · {r.seconds}s
                  </button>
                ))}
              </div>
              <Dump data={trace[step]} />
            </>
          )}
        </>
      )}
      {error && <p role="alert">{error}</p>}
    </div>
  );
}
export default function Watermark({ back }) {
  const [data, set] = useState(null),
    [error, E] = useState(""),
    [name, N] = useState("returns_analytics"),
    [page, V] = useState(0),
    [loading, L] = useState(false);
  async function load() {
    L(true);
    E("");
    try {
      const r = await call("catalog");
      if (!Object.keys(r.data.products).length)
        throw Error(
          "The retail demo is not activated. Run Retail/build.py in a fresh project.",
        );
      if (!r.data.products[name]) N(Object.keys(r.data.products)[0]);
      set(r.data);
    } catch (e) {
      set(null);
      E(e.message);
    } finally {
      L(false);
    }
  }
  useEffect(() => {
    location.hash = "watermark";
    load();
  }, []);
  return (
    <div className="wm">
      <div className="wmhead">
        <button
          onClick={() => {
            history.replaceState(null, "", location.pathname);
            back();
          }}
        >
          <ArrowLeft size={17} />
          <Waypoints color="#542ed5" />
          Graph Lab
        </button>
        <b>Watermark</b>
        <button
          onClick={() => {
            location.hash = "department";
            location.reload();
          }}
        >
          <Network size={16} />
          Department store
        </button>
        <button onClick={() => { location.hash = "meridian"; location.reload(); }}>Migration lab ↗</button>
        <span>Local DuckDB</span>
        <button disabled={loading} onClick={load}>
          <RefreshCw size={16} />
          {loading ? "Checking…" : "Refresh"}
        </button>
      </div>
      {error && <p role="alert">{error}</p>}
      {data && (
        <div className="wmContent">
          <div className="wmrow">
            <h1>Semantic products</h1>
            <small>Revision {short(data.revision)}</small>
          </div>
          <div className="wmrow products">
            {Object.entries(data.products).map(([id, p]) => (
              <button
                key={id}
                onClick={() => N(id)}
                className={name === id ? "picked" : ""}
              >
                <Table2 size={18} />
                {title(p.spec.source)}
                <span className={p.status === "confirmed" ? "ok" : "hold"}>
                  {p.status === "confirmed" ? "Confirmed" : "Held"}
                </span>
              </button>
            ))}
          </div>
          <div className="wmrow wmTabs">
            {views.map(([v, Icon], i) => (
              <button
                className={page === i ? "picked" : ""}
                key={i}
                onClick={() => V(i)}
              >
                <Icon size={15} />
                {v}
              </button>
            ))}
          </div>
          {data.products[name].status !== "confirmed" && (
            <p role="alert">{data.products[name].status}</p>
          )}
          {page === 0 ? (
            <Graph {...{ data, name, choose: N, view: V }} />
          ) : (
            <Panel
              key={name + page + data.revision}
              {...{ name, page, data, reload: load }}
            />
          )}
        </div>
      )}
    </div>
  );
}
