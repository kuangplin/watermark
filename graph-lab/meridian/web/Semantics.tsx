import { useState } from "react";
import { ArrowRight, Boxes, Database, GitBranch, Network, Play, Users } from "lucide-react";
import { call, useQuery, type Reply } from "./api";
import {
  Badge,
  Code,
  Fields,
  format,
  Head,
  Jump,
  need,
  Panel,
  Pending,
  Select,
  Table,
  Tabs,
  title,
  type MetricProps,
  type PageProps,
} from "./shared";

const names: Record<string, string> = {
  week_id: "Fiscal week",
  tier_at_sale: "Tier at sale",
  region_name: "Region",
  department_name: "Department",
  store_name: "Store",
  promo_name: "Promotion",
  event_name: "Event",
  brand_name: "Brand",
  segment_name: "Segment",
  line_id: "Sale line",
  day_id: "Day",
  sold: "Sale date",
  snapshot_day: "Snapshot day",
  "": "Total",
};
const label = (name: string) => names[name] ?? title(name);

function MetricSelect({ data, metric, choose }: MetricProps) {
  return (
    <Select
      label="Business metric"
      items={Object.keys(data.catalog.metrics)}
      value={metric}
      onChange={choose}
    />
  );
}
export function Metrics(props: MetricProps) {
  const { data, metric, choose, go } = props;
  const spec = need(data.catalog.metrics[metric]),
    model = need(data.catalog.models[spec.model]);
  const [group, setGroup] = useState("week_id"),
    [tab, set] = useState("Results");
  const [cohort, filter] = useState("All customers");
  const dim = model.dimensions.includes(group) ? group : "";
  const filters =
    model.dimensions.includes("audience") && cohort !== "All customers" ? { audience: cohort } : undefined;
  const { value: x, error } = useQuery("metric", { name: metric, group: dim, filters });
  return (
    <>
      <Panel extra="stack">
        <div className="inputs">
          <label>
            Metric
            <MetricSelect {...props} />
          </label>
          <label>
            Breakdown
            <Select
              label="Metric breakdown"
              value={dim}
              items={["", ...model.dimensions]}
              labels={names}
              onChange={setGroup}
            />
          </label>
          {model.dimensions.includes("audience") && (
            <label>
              Audience
              <Select
                label="Audience"
                items={["All customers", "Member", "Guest"]}
                value={cohort}
                onChange={filter}
              />
            </label>
          )}
        </div>
        <div className="rule" />
        <Head
          actions={
            <Badge>
              {title(spec.owner)} · v{data.catalog.version}
            </Badge>
          }
        >
          {title(metric)}
        </Head>
        <p>{spec.description}.</p>
        <div className="formula">{spec.expression}</div>
        <div className="row">
          <p className="muted small">
            Model · {spec.model} &nbsp; / &nbsp; Grain · {model.key} &nbsp; / &nbsp; Unit · {spec.unit}
          </p>
          <Jump onClick={() => go(5)}>Trace definition</Jump>
        </div>
        {spec.inputs.length > 0 && (
          <div className="buttons">
            {spec.inputs.map((key) => (
              <button className="pill" key={key} onClick={() => choose(key)}>
                {title(key)}
                <ArrowRight size={15} />
              </button>
            ))}
          </div>
        )}
      </Panel>
      <Panel>
        <Tabs
          label="Metric inspector"
          items={["Results", "Generated SQL", "Model SQL", "Lineage", "Query plan"]}
          active={tab}
          change={set}
        />
        {!x ? (
          <Pending error={error} />
        ) : tab === "Results" ? (
          <div className="stack">
            <div className="row">
              <h3>
                {dim ? title(metric) + " by " + label(dim).toLowerCase() : "Total for the reporting window"}
              </h3>
              <span className="muted small">{x.ms} ms · DuckDB</span>
            </div>
            {dim ? (
              <Table data={x} unit={spec.unit} />
            ) : (
              <div className="bigNumber">
                {x.rows[0]?.[0] == null ? "Undefined" : format(Number(x.rows[0][0]), spec.unit)}
              </div>
            )}
            <p className="small muted">
              {spec.operator === "ratio"
                ? "The ratio is recomputed in each group. A zero denominator returns NULL."
                : spec.operator === "distinct"
                  ? "Distinct counts can overlap across groups. Summing them may overcount."
                  : model.latest
                    ? "Only the latest balance is included."
                    : "The compiler checks that the output preserves the anchor keys."}
            </p>
          </div>
        ) : tab === "Lineage" ? (
          <Table data={{ columns: ["Product", "Owner", "Run"], rows: x.sources }} />
        ) : (
          <Code
            wrap={tab !== "Query plan"}
            language={tab}
            text={
              tab === "Generated SQL"
                ? x.sql + "\n-- Parameters " + JSON.stringify(x.params)
                : tab === "Model SQL"
                  ? x.modelSql
                  : (x.plan ?? "")
            }
          />
        )}
      </Panel>
    </>
  );
}

// A model-level dependency means "review this metric", even when its formula ignores the edited field.
export function Impact({ source, visit }: { source: string; visit: (metric: string) => void }) {
  const { value: x, error } = useQuery("impact", { name: source });
  if (!x) return <Pending error={error} />;
  const owners = Array.from(new Set(x.rows.map((row) => row[2])));
  return (
    <div className="stack">
      <div>
        <h3>
          {x.rows.length} metrics · {owners.length} {owners.length === 1 ? "owner" : "owners"}
        </h3>
        <p className="muted small">
          {x.rows.length
            ? "Review metrics that use this source through a model. An edit can leave some values unchanged. Select a metric to trace it."
            : "No model reads this table. Check the physical relationships before changing its keys."}
        </p>
      </div>
      {owners.map((owner) => (
        <div key={owner} className="impactGroup">
          <strong>{title(owner)}</strong>
          <div className="buttons">
            {x.rows
              .filter((row) => row[2] === owner)
              .map(([name, model]) => (
                <button key={name} className="pill" title={"Via " + title(model)} onClick={() => visit(name)}>
                  {title(name)}
                </button>
              ))}
          </div>
        </div>
      ))}
      <details>
        <summary>Inspect reverse SPARQL</summary>
        <Code language="SPARQL" text={x.sparql} />
      </details>
    </div>
  );
}

export function Knowledge(props: MetricProps) {
  const { metric, go, choose, data } = props;
  const [tab, set] = useState("Lineage"),
    [product, select] = useState("purchases");
  const { value: x, error } = useQuery("lineage", { name: metric });
  const spec = need(data.catalog.metrics[metric]);
  const model = need(data.catalog.models[spec.model]);
  const sources = x?.rows.map((row) => row[0]) ?? [];
  const source = sources.includes(product) ? product : (sources[0] ?? "");
  const map = x?.mappings[source];
  return (
    <>
      <Panel>
        <Head actions={<MetricSelect {...props} />}>Metric relationships</Head>
        <div className="network">
          <div className="nodeCol">
            <button className="node tealNode" onClick={() => set("Triples")}>
              <Users />
              <span>
                <small>Owner</small>
                {title(spec.owner)}
              </span>
            </button>
            <button className="node" onClick={() => set("Lineage")}>
              <Database />
              <span>
                <small>Model · {model.key}</small>
                {title(spec.model)}
              </span>
            </button>
          </div>
          <div className="branches left">
            <span>owner</span>
            <span>usesModel</span>
          </div>
          <button className="node mainNode" onClick={() => go(4)}>
            <Network />
            <span>
              <small>Metric</small>
              {title(metric)}
            </span>
          </button>
          <div className="branches right">
            <span>dimension</span>
            <span>dependsOn</span>
          </div>
          <div className="nodeCol">
            <button className="node purpleNode" onClick={() => set("Triples")}>
              <Boxes />
              <span>
                <small>{model.dimensions.length} dimensions</small>
                {label(model.dimensions[0] ?? "")}
              </span>
            </button>
            <button className="node" onClick={() => set("R2RML")}>
              <GitBranch />
              <span>
                <small>Upstream</small>
                {sources.length} products
              </span>
            </button>
          </div>
        </div>
        <div className="row compactRow">
          <span className="muted small">OWL infers upstream dependencies from direct lineage.</span>
          {spec.inputs.length ? (
            <div className="buttons">
              {spec.inputs.map((k) => (
                <button className="pill" key={k} onClick={() => choose(k)}>
                  {title(k)}
                </button>
              ))}
            </div>
          ) : (
            <Jump onClick={() => go(4)}>Open calculation</Jump>
          )}
        </div>
      </Panel>
      <Panel>
        <Head actions={<Jump onClick={() => go(6)}>Open virtual graph</Jump>}>Metadata inspector</Head>
        <Tabs
          items={["Lineage", "Impact", "SPARQL", "Triples", "R2RML", "SHACL"]}
          active={tab}
          change={set}
        />
        {!x ? (
          <Pending error={error} />
        ) : tab === "Lineage" ? (
          <div className="stack">
            <p>
              {x.rows.length} source products found in {x.triples.toLocaleString()} metadata triples.
            </p>
            <Table data={{ columns: ["Product", "Owner", "Watermark run"], rows: x.rows }} />
          </div>
        ) : tab === "Impact" ? (
          <div className="stack">
            <div className="row">
              <p>What needs review if this source changes?</p>
              <Select label="Impact source" value={source} items={sources} onChange={select} />
            </div>
            <Impact
              source={source}
              visit={(key) => {
                choose(key);
                set("Lineage");
              }}
            />
          </div>
        ) : tab === "Triples" ? (
          <div className="stack">
            <p>
              Subject · <code>metric/{metric}</code>
            </p>
            <Table data={{ columns: ["Predicate", "Object"], rows: x.triplesForMetric }} />
          </div>
        ) : tab === "R2RML" ? (
          <div className="stack">
            <div className="row">
              <p>One IRI per {data.catalog.products[source]?.key}.</p>
              <Select label="Mapping source" value={source} items={sources} onChange={select} />
            </div>
            <Code language="R2RML · Turtle" text={map ?? ""} />
          </div>
        ) : (
          <Code language={tab} text={tab === "SPARQL" ? x.sparql : x.shapes} />
        )}
      </Panel>
    </>
  );
}

export function Virtual({ go }: PageProps) {
  const initial = useQuery("graph");
  const [live, replace] = useState<Reply<"graph">>(),
    [busy, working] = useState(false),
    [error, fail] = useState("");
  const [tab, set] = useState("Bindings"),
    [variable, pick] = useState("gross");
  const x = live ?? initial.value;
  if (!x) return <Pending error={initial.error} />;
  const rdf = x.materialized,
    v = x.virtual,
    columns = Object.keys(need(v.bindings[0])),
    map = need(rdf.variables[variable]);
  async function refresh() {
    working(true);
    fail("");
    try {
      replace(await call("graph", { refresh: true }));
    } catch (e) {
      fail(String(e));
    } finally {
      working(false);
    }
  }
  return (
    <>
      <Panel extra="stack">
        <Head
          actions={
            x.canRefresh ? (
              <button className="primary" disabled={busy} onClick={refresh}>
                <Play />
                {busy ? "Running…" : "Run Ontop"}
              </button>
            ) : (
              <Badge>Sample replay</Badge>
            )
          }
        >
          Graph comparison
        </Head>
        <div className="stats">
          <div>
            <small>Materialized RDF</small>
            <b>{rdf.triples} triples</b>
            <span>
              {rdf.buildMs} ms to build · {rdf.queryMs} ms to query
            </span>
          </div>
          <div>
            <small>Virtual · {x.live ? "live run" : "recorded run"}</small>
            <b>{v.bindings.length} bindings</b>
            <span>{v.ms} ms including JVM startup</span>
          </div>
          <div>
            <small>Verified member sales</small>
            <b>
              {format(
                Object.values(x.events).reduce((a, b) => a + b, 0),
                "USD",
              )}
            </b>
            <span>Last week · two events</span>
          </div>
        </div>
        <div className="row">
          <Badge>All bindings match</Badge>
          <Jump onClick={() => go(9)}>Compare four paths</Jump>
        </div>
        <p className="small muted">
          RDFLib rebuilds the graph on each visit. The virtual query reads DuckDB through R2RML. Timings cover
          different work and are illustrative.
        </p>
        {error && <Pending error={error} />}
      </Panel>
      <Panel>
        <Head
          actions={
            <Select
              label="SPARQL variable"
              value={variable}
              items={columns}
              labels={Object.fromEntries(columns.map((k) => [k, "?" + k]))}
              onChange={pick}
            />
          }
        >
          Query debugger
        </Head>
        <div className="binding">
          <code>?{variable}</code>
          <ArrowRight />
          <code>ex:{map.predicate}</code>
          <ArrowRight />
          <code>
            {map.table}.{map.column}
          </code>
        </div>
        <Tabs
          items={["Bindings", "SPARQL", "Mapping", "Ontop SQL", "Query plan", "Run ID"]}
          active={tab}
          change={set}
        />
        {tab === "Bindings" ? (
          <div className="stack">
            <p>
              Six lines expand to ten bindings. L5 has two allocations and two refunds. Select a variable to
              move its values to the first column.
            </p>
            {(() => {
              const order = [variable, ...columns.filter((k) => k !== variable)];
              return (
                <Table data={{ columns: order, rows: v.bindings.map((r) => order.map((c) => r[c] ?? "")) }} />
              );
            })()}
          </div>
        ) : tab === "Mapping" ? (
          <Fields
            values={{
              Variable: "?" + variable,
              Predicate: "ex:" + map.predicate,
              Table: map.table,
              Column: map.column,
              "IRI template": map.template,
            }}
          />
        ) : tab === "Run ID" ? (
          <Fields
            values={{
              "Query ID": v.id,
              Package: v.id ? "Verified against the selected release set" : "—",
              Source: x.live ? "Fresh Ontop execution" : "Recorded Ontop execution",
            }}
          />
        ) : (
          <Code
            language={tab}
            wrap={tab !== "Query plan"}
            text={tab === "SPARQL" ? x.sparql : tab === "Ontop SQL" ? v.sql : x.plan}
          />
        )}
      </Panel>
    </>
  );
}
