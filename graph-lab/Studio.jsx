import React, { useState as state, useEffect, useRef } from "react";
import {
  Waypoints,
  Settings,
  Search,
  Layers,
  Play,
  Pause,
  Sparkles,
  MousePointer2,
  Hand,
  Scan,
  Plus,
  Minus,
  Maximize,
  X,
  Copy,
  Check,
  FileText,
  ChartNoAxesColumnIncreasing as Chart,
  Landmark,
  Table2,
  Tag,
  Footprints,
  Shirt,
  ShoppingBag,
  Workflow,
  ArrowRight,
} from "lucide-react";
import "./studio.css";
const titles = {
  NetSales: "Net Sales",
  GrossSales: "Gross Sales",
  Returns: "Returns",
  Discounts: "Discounts",
  Lines: "Line Count",
};
function Tool({ icon: I, title, onClick, active }) {
  return (
    <button
      type="button"
      title={title}
      aria-label={title}
      className={active ? "on" : ""}
      onClick={onClick}
    >
      <I size={20} />
    </button>
  );
}
const clock = (n) => "0:" + String(n).padStart(2, "0");
function pct(a, b) {
  return (
    (a < b ? "▼ −" : a > b ? "▲ " : "") +
    (b ? Math.abs(((a - b) / b) * 100).toFixed(1) : "0") +
    "%"
  );
}
function Inspector({ run, selected, setSelected, close, stage, steps, go }) {
  const [mode, change] = state(0),
    [result, show] = state(null),
    [copied, copy] = state(false);
  const ctx = run.steps[1].binding,
    metric = ctx.metric,
    title = titles[metric],
    plan = run.steps[2];
  const query =
    "PREFIX : <https://lab.example/>\nPREFIX prov: <http://www.w3.org/ns/prov#>\n\nSELECT ?owner ?source ?dimension\nWHERE {\n  :" +
    metric +
    ' :model ?model .\n  ?model :owner ?owner ;\n    prov:wasDerivedFrom ?source ;\n    :dimension ?dimension ;\n    :status "certified" .\n}\nORDER BY ?dimension';
  const contract = {
    Metric: ":" + metric,
    Expression: plan.expression,
    Grain: ctx.grain,
    Owner: ctx.owner,
    Source: ctx.source,
  };
  async function inspect() {
    try {
      let r = await fetch("/api/inspect?metric=" + metric);
      show((await r.json()).rows);
    } catch {
      show([["Query failed"]]);
    }
  }
  const detail = selected && selected.name !== title;
  return (
    <div className="inspect">
      <div className="insHead">
        <Chart size={30} />
        <div>
          {stage >= 0 ? steps[stage] : selected?.name || title}
          <span>
            {stage >= 0 ? "Execution replay" : selected?.kind || "Metric"}
          </span>
        </div>
        <Tool title="Close inspector" icon={X} onClick={close} />
      </div>
      {stage >= 0 ? (
        <>
          <p>Step {stage + 1} of 6</p>
          <pre>{JSON.stringify(run.steps[stage], null, 2)}</pre>
          <button onClick={() => go(0)}>Full execution trace →</button>
        </>
      ) : (
        <>
          {detail && (
            <div className="detail">
              {selected.info}
              <button onClick={() => setSelected(null)}>Back to {title}</button>
            </div>
          )}
          <div className="switch">
            {["SPARQL", "Metric Contract"].map((s, i) => (
              <button
                key={s}
                className={mode === i ? "chosen" : ""}
                onClick={() => change(i)}
              >
                {s}
              </button>
            ))}
          </div>
          {mode === 0 ? (
            <>
              <div className="editor">
                <Tool
                  title="Copy SPARQL"
                  icon={copied ? Check : Copy}
                  onClick={async () => {
                    await navigator.clipboard.writeText(query);
                    copy(true);
                    setTimeout(() => copy(false), 1300);
                  }}
                />
                {query.split("\n").map((line, i) => (
                  <div key={i}>
                    <span>{i + 1}</span>
                    {line
                      .split(/(PREFIX|SELECT|WHERE|ORDER BY|<.*?>|\?\w+|:\w+)/g)
                      .map((v, j) => (
                        <span
                          key={j}
                          style={{
                            color: /^[A-Z]/.test(v)
                              ? "#004fde"
                              : /^[<:]/.test(v)
                                ? "#00765b"
                                : v.startsWith("?")
                                  ? "#035f91"
                                  : "",
                          }}
                        >
                          {v}
                        </span>
                      ))}
                  </div>
                ))}
              </div>
              <button className="runBtn" onClick={inspect}>
                <Play size={15} fill="currentColor" />
                Run
              </button>
              {result && (
                <div className="detail">
                  <b>Owner · Source · Dimension</b>
                  {result.map((r) => (
                    <div key={r.join()}>{r.join(" · ")}</div>
                  ))}
                </div>
              )}
            </>
          ) : (
            <pre>
              {JSON.stringify(
                { ...plan.contract, version: ctx.version },
                null,
                2,
              )}
            </pre>
          )}
          <div className="contract">
            <div>
              <FileText size={18} />
              Metric Contract
            </div>
            {Object.entries(contract).map(([k, v]) => (
              <div key={k}>
                <span>{k}</span>
                <code>{v}</code>
              </div>
            ))}
          </div>
        </>
      )}
    </div>
  );
}
function Canvas({ run, select, selected, go, execute, grid }) {
  const [zoom, Z] = state(1),
    [pos, P] = state([0, 0]),
    [pan, H] = state(false);
  const drag = useRef(),
    svg = useRef();
  const ctx = run.steps[1].binding,
    a = run.steps[5],
    title = titles[ctx.metric],
    fmt = (x) => (a.money ? "$" : "") + x.toLocaleString("en-US");
  const items = Object.entries(a.groups),
    channel = run.steps[0].filters.channel;
  const nodes = [],
    edges = [];
  function node(x, y, w, h, name, I, kind, info, vals, active = false) {
    const metric = kind === "Metric",
      chosen = selected ? selected.name === name : metric;
    nodes.push({
      x,
      y,
      w,
      h,
      name,
      I,
      kind,
      info,
      vals,
      active,
      metric,
      chosen,
    });
  }
  function edge(path, label, x, y) {
    edges.push({ path, label, x, y });
  }
  node(380, 193, 290, 120, title, Chart, "Metric", "", [a.now, a.prior]);
  node(
    90,
    65,
    178,
    64,
    ctx.owner,
    Landmark,
    "Owner",
    "Certifies the SalesModel definition, version " + ctx.version + ".",
  );
  node(
    70,
    248,
    190,
    64,
    ctx.source,
    Table2,
    "DuckDB table",
    "One row per " +
      ctx.grain +
      ". Joined to calendar on " +
      ctx.key +
      " (" +
      ctx.cardinality +
      ").",
  );
  node(
    855,
    230,
    190,
    64,
    "Channel",
    Tag,
    "Dimension",
    "Choose Online or Store to rerun the query with that channel.",
  );
  edge("M380 222 C328 222 326 97 268 97", "ownedBy", 346, 137);
  edge("M380 272 C318 272 325 280 260 280", "derivedFrom", 320, 253);
  edge("M670 251 C760 222 764 262 855 262", "hasDimension", 761, 226);
  ["Online", "Store"].forEach((n, i) => {
    const y = 317 + i * 57;
    node(
      920,
      y,
      156,
      43,
      n,
      Tag,
      "Channel filter",
      "Selected channel for this analysis.",
      null,
      channel === n,
    );
    edge(
      "M880 294 V" +
        (y + 6) +
        " Q880 " +
        (y + 22) +
        " 896 " +
        (y + 22) +
        " H920",
    );
  });
  const width = Math.min(220, 950 / items.length),
    center = items.length > 4 ? 495 : 525;
  items.forEach(([n, vals], i) => {
    const x = center + (i - (items.length - 1) / 2) * width;
    node(
      x - (width - 18) / 2,
      500,
      width - 18,
      112,
      n,
      { Footwear: Footprints, Apparel: Shirt, Accessories: ShoppingBag }[n] ||
        Tag,
      a.dimension,
      "Last week " +
        fmt(vals[0]) +
        " · Previous week " +
        fmt(vals[1]) +
        " · " +
        pct(...vals),
      vals,
    );
    edge(
      "M525 313 V407 C525 454 " + x + " 399 " + x + " 500",
      i === 0 ? "by " + a.dimension : null,
      525,
      375,
    );
  });
  function choose(n) {
    select(n);
    if (n.kind === "Channel filter") {
      const f = run.steps[0];
      execute(
        n.name +
          " " +
          f.term +
          (f.filters.region ? " in " + f.filters.region : "") +
          " last week by " +
          f.group_by,
      );
    }
  }
  const reset = () => {
    P([0, 0]);
    Z(1);
  };
  return (
    <div className={"canvas " + (grid ? "dots" : "")}>
      <svg
        ref={svg}
        viewBox="0 0 1100 665"
        style={{ cursor: pan ? "grab" : "default", touchAction: "none" }}
        onPointerDown={(e) => {
          if (!pan && e.target.closest("[role]")) return;
          svg.current.setPointerCapture(e.pointerId);
          drag.current = [e.clientX, e.clientY, ...pos];
        }}
        onPointerMove={(e) => {
          if (drag.current) {
            let [x, y, u, v] = drag.current,
              s = svg.current.getScreenCTM().a;
            P([u + (e.clientX - x) / s, v + (e.clientY - y) / s]);
          }
        }}
        onLostPointerCapture={() => (drag.current = null)}
      >
        <defs>
          <marker
            id="arr"
            viewBox="0 0 10 10"
            refX="9"
            refY="5"
            markerWidth="5"
            markerHeight="5"
            orient="auto"
          >
            <path fill="#0665e8" d="M0 0 L10 5 L0 10Z" />
          </marker>
        </defs>
        <g
          transform={
            "translate(" +
            (550 + pos[0]) +
            " " +
            (332 + pos[1]) +
            ") scale(" +
            zoom +
            ") translate(-550 -332)"
          }
        >
          {edges.map(({ path }, i) => (
            <path
              key={i}
              d={path}
              stroke="#0665e8"
              strokeWidth="2.7"
              fill="none"
              markerEnd="url(#arr)"
            />
          ))}
          {edges.map(
            ({ label, x, y }) =>
              label && (
                <g key={label} transform={"translate(" + x + " " + y + ")"}>
                  <rect
                    x={-label.length * 4.6 - 11}
                    y="-14"
                    width={label.length * 9.2 + 22}
                    height="28"
                    rx="14"
                    fill="#d6fbf5"
                    stroke="#009689"
                  />
                  <text textAnchor="middle" y="5" fontSize="15">
                    {label}
                  </text>
                </g>
              ),
          )}
          {nodes.map((n) => (
            <g
              key={n.kind + n.name}
              role="button"
              tabIndex="0"
              aria-label={n.name}
              style={{
                cursor: "pointer",
                pointerEvents: pan ? "none" : "auto",
              }}
              onClick={() => choose(n)}
              onKeyDown={(e) => {
                if (e.key === "Enter") choose(n);
              }}
              transform={"translate(" + n.x + " " + n.y + ")"}
            >
              <rect
                width={n.w}
                height={n.h}
                rx="11"
                stroke={n.chosen ? "#0064ed" : n.active ? "#009a89" : "#91aff1"}
                strokeWidth={n.chosen ? 4 : 1.4}
                fill={
                  n.active
                    ? "#dcfbf6"
                    : n.metric
                      ? "#edf6ff"
                      : n.kind === "Dimension" || n.kind === "Owner"
                        ? "#e6edff"
                        : "#fff"
                }
                className="block"
              />
              <n.I
                x={n.w < 150 ? 8 : 17}
                y={n.vals ? 18 : n.h / 2 - 13}
                size={n.w < 150 ? 20 : 26}
                color={n.metric ? "#009583" : "#144fc4"}
              />
              <text
                x={n.w < 150 ? 34 : 54}
                y={n.vals ? 38 : n.h / 2 + 7}
                fontSize={n.metric ? 24 : n.w < 150 ? 16 : 19}
              >
                {n.name}
              </text>
              {n.vals && (
                <>
                  <text
                    x={n.metric ? 54 : n.w / 2}
                    textAnchor={n.metric ? "start" : "middle"}
                    y="72"
                    fontSize={n.metric ? 23 : 19}
                  >
                    {fmt(n.vals[0])}
                  </text>
                  <text
                    x={n.metric ? 177 : n.w / 2}
                    textAnchor={n.metric ? "start" : "middle"}
                    y={n.metric ? 71 : 98}
                    fontSize="16"
                    fill={n.vals[0] < n.vals[1] ? "#c52134" : "#00806d"}
                  >
                    {pct(...n.vals)}
                  </text>
                  {n.metric && (
                    <text x="54" y="101" fontWeight="450" fontSize="16">
                      vs {fmt(n.vals[1])} (previous week)
                    </text>
                  )}
                </>
              )}
            </g>
          ))}
        </g>
      </svg>
      <div className="tools">
        <Tool
          icon={MousePointer2}
          title="Select"
          active={!pan}
          onClick={() => H(false)}
        />
        <Tool icon={Hand} title="Pan" active={pan} onClick={() => H(true)} />
        <Tool icon={Workflow} title="Browse triples" onClick={() => go(1)} />
        <Tool icon={Scan} title="Fit graph" onClick={reset} />
      </div>
      <div className="zoom">
        <Tool
          icon={Plus}
          title="Zoom in"
          onClick={() => Z(Math.min(3, zoom + 0.2))}
        />
        <button onClick={reset}>{Math.round(zoom * 100)}%</button>
        <Tool
          icon={Minus}
          title="Zoom out"
          onClick={() => Z(Math.max(0.4, zoom - 0.2))}
        />
        <Tool
          icon={Maximize}
          title="Fullscreen"
          onClick={() =>
            document.fullscreenElement
              ? document.exitFullscreen()
              : document.querySelector(".studio").requestFullscreen()
          }
        />
      </div>
      <button className="mini" title="Reset view" onClick={reset}>
        <svg viewBox="0 0 1100 665">
          {edges.map((e, i) => (
            <path
              key={i}
              d={e.path}
              stroke="#7e91ce"
              strokeWidth="9"
              fill="none"
            />
          ))}
          {nodes.map((n) => (
            <rect
              key={n.name}
              x={n.x}
              y={n.y}
              width={n.w}
              height={n.h}
              rx="18"
              fill={n.metric ? "#58cdbb" : "#8eacf3"}
            />
          ))}
          <rect
            x={550 - (550 + pos[0]) / zoom}
            y={332 - (332 + pos[1]) / zoom}
            width={1100 / zoom}
            height={665 / zoom}
            stroke="#4786df"
            strokeWidth="12"
            fill="none"
          />
        </svg>
      </button>
    </div>
  );
}
export default function Studio({
  q,
  type,
  run,
  err,
  go,
  examples,
  tabs,
  steps,
  stale,
  setStale,
  execute,
}) {
  const [menu, M] = state(""),
    [selected, S] = state(null),
    [visible, V] = state(true),
    [time, T] = state(0),
    [playing, A] = state(false),
    [speed, B] = state(1),
    [grid, G] = state(true);
  const valid = run?.state === "Verified",
    a = valid && run.steps[5],
    fmt = (v) => (a.money ? "$" : "") + v.toLocaleString("en-US");
  useEffect(() => {
    if (!playing) return;
    let id = setInterval(() => T((t) => Math.min(48, t + 1)), 1000 / speed);
    return () => clearInterval(id);
  }, [playing, speed]);
  useEffect(() => {
    if (time === 48) A(false);
  }, [time]);
  useEffect(() => {
    T(0);
    A(false);
    S(null);
    V(true);
  }, [run]);
  const toggle = (x) => M(menu === x ? "" : x);
  return (
    <div className="studio">
      <div className="topbar">
        <Waypoints color="#6325e5" size={32} />
        Graph Lab
        <button
          style={{ fontSize: 14, color: "#0062e9" }}
          onClick={() => go(-2)}
        >
          Watermark ↗
        </button>
        <div style={{ flex: 1 }} />
        <Tool
          icon={Search}
          title="Example questions"
          onClick={() => toggle("examples")}
        />
        <Tool
          icon={Layers}
          title="Workspace views"
          onClick={() => toggle("views")}
        />
        <Tool
          icon={Settings}
          title="View settings"
          onClick={() => toggle("settings")}
        />
      </div>
      {menu && (
        <div className="popup">
          <b>
            {
              {
                views: "Workspace views",
                examples: "Example questions",
                settings: "View settings",
              }[menu]
            }
          </b>
          {menu === "settings" ? (
            <>
              <button onClick={() => G(!grid)}>
                {grid ? "Hide" : "Show"} dotted grid
              </button>
              <button
                onClick={() => {
                  V(!visible);
                  M("");
                }}
              >
                {visible ? "Hide" : "Show"} inspector
              </button>
            </>
          ) : (
            (menu === "views" ? tabs : examples).map((x, i) => (
              <button
                key={x}
                onClick={() => {
                  M("");
                  menu === "views" ? go(i) : execute(x, i === 9);
                }}
              >
                {i === 9 ? "Simulate stale data" : x}
              </button>
            ))
          )}
        </div>
      )}
      <div className="work" onClick={() => M("")}>
        <div className="left">
          <form
            className="ask"
            onSubmit={(e) => {
              e.preventDefault();
              execute(q, stale);
            }}
          >
            <Tool
              icon={Sparkles}
              title="Examples"
              onClick={() => setTimeout(() => M("examples"), 0)}
            />
            <input
              aria-label="Business question"
              value={q}
              required
              maxLength={300}
              onChange={(e) => {
                type(e.target.value);
                setStale(false);
              }}
            />
            {valid && (
              <button
                type="button"
                className="summary"
                title="Open execution trace"
                onClick={() => go(0)}
              >
                {fmt(a.prior)} <ArrowRight color="#008a7c" size={18} />{" "}
                {fmt(a.now)}
              </button>
            )}
            <button className="runBtn">
              <Play size={16} fill="currentColor" />
              Run
            </button>
          </form>
          {run && run.question !== q ? (
            <div className="empty">
              Run the edited question to update the graph.
            </div>
          ) : valid ? (
            <Canvas
              key={run.steps[4].query_id}
              {...{ run, selected, go, execute, grid }}
              select={(n) => {
                S(n);
                V(true);
                T(0);
                A(false);
              }}
            />
          ) : (
            <div className="empty">
              <h2>{err || run?.state || "Running…"}</h2>
              <p>{run?.message}</p>
              {run && (
                <button onClick={() => go(0)}>Review execution trace →</button>
              )}
            </div>
          )}
        </div>
        {valid && visible && run.question === q && (
          <Inspector
            key={run.steps[4].query_id}
            {...{ run, selected, steps, go }}
            setSelected={S}
            close={() => V(false)}
            stage={time > 0 || playing ? Math.min(5, Math.floor(time / 8)) : -1}
          />
        )}
      </div>
      {valid && q === run.question && (
        <div className="player">
          <Tool
            title={playing ? "Pause" : "Play execution trace"}
            icon={playing ? Pause : Play}
            onClick={() => {
              V(true);
              if (time === 48) T(0);
              A(!playing);
            }}
          />
          <span>{clock(time)} / 0:48</span>
          <input
            type="range"
            aria-label="Execution replay"
            min="0"
            max="48"
            value={time}
            onChange={(e) => {
              V(true);
              T(+e.target.value);
            }}
          />
          <select
            aria-label="Playback speed"
            value={speed}
            onChange={(e) => B(+e.target.value)}
          >
            {[0.5, 1, 1.5, 2, 4].map((s) => (
              <option value={s} key={s}>
                {s}×
              </option>
            ))}
          </select>
          <Tool
            icon={Layers}
            title="Full execution trace"
            onClick={() => go(0)}
          />
        </div>
      )}
    </div>
  );
}
