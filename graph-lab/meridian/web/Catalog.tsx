import React, { useState } from "react";
import { ArrowRight, CheckCircle2, Database } from "lucide-react";
import { Impact } from "./Semantics";
import { useQuery, type Reply } from "./api";
import {
  Badge,
  Code,
  Fields,
  Head,
  Jump,
  need,
  Panel,
  Pending,
  Select,
  Table,
  Tabs,
  title,
  type PageProps,
} from "./shared";

type CatalogProps = PageProps & {
  choose: (name: string) => void;
  product: string;
  select: (name: string) => void;
  page: number;
};
export function Warehouse(props: CatalogProps) {
  const { data, product, select, page } = props;
  const { value, error } = useQuery("product", { name: product });
  const p = need(data.catalog.products[product]);
  return (
    <>
      <Panel extra="selector">
        <div className="row">
          <div className="buttons">
            <Database className="blue" />
            <div>
              <h3>{page === 1 ? "legacy.duckdb" : p.entity}</h3>
              <p className="muted small">
                {page === 1
                  ? Object.keys(data.profile.tables).length + " tables · 3 legacy views"
                  : title(p.owner) + " · " + p.rows + " records"}
              </p>
            </div>
          </div>
          <label>
            Product{" "}
            <Select
              label="Data product"
              value={product}
              items={Object.keys(data.catalog.products)}
              onChange={select}
            />
          </label>
        </div>
      </Panel>
      {!value ? (
        <Pending error={error} />
      ) : page === 1 ? (
        <Inventory key={product} details={value} {...props} />
      ) : page === 2 ? (
        <Stages key={product} details={value} {...props} />
      ) : (
        <Contract key={product} details={value} {...props} />
      )}
    </>
  );
}

type ProductProps = CatalogProps & { details: Reply<"product"> };
function Inventory({ details: x, data, go, select }: ProductProps) {
  const [tab, set] = useState("Source rows");
  const [query, search] = useState("");
  const items = Object.entries(data.profile.tables).filter(([k]) => k.includes(query.trim().toLowerCase()));
  const upstream = x.proposals;
  return (
    <div className="master">
      <Panel extra="catalogList">
        <Head>Tables</Head>
        <input
          aria-label="Search tables"
          placeholder="Find a table"
          value={query}
          onChange={(e) => search(e.target.value)}
        />
        <div className="scrollList">
          {items.map(([name, table]) => (
            <button onClick={() => select(name)} key={name} aria-pressed={name === x.name}>
              {name}
              <span>{table.rows}</span>
            </button>
          ))}
          {!items.length && <p className="muted padded">No tables found.</p>}
        </div>
      </Panel>
      <Panel>
        <Head actions={<Jump onClick={() => go(2)}>Follow delivery</Jump>}>{x.name}</Head>
        <Tabs
          items={["Source rows", "Profile", "Proposed links", "Legacy views"]}
          active={tab}
          change={set}
        />
        <div className="stack">
          {tab === "Source rows" ? (
            <>
              <p>
                One record per <b>{x.product.key}</b>. The source stays available while the new product runs
                alongside it.
              </p>
              <Table data={need(x.layers.source).data} />
              <Code
                language="Read-only profile"
                text={"watermark semantic profile --database legacy.duckdb"}
              />
            </>
          ) : tab === "Profile" ? (
            <>
              <p>
                These fields happen to be unique in this sample. The business key requires an owner’s
                decision.
              </p>
              <Table
                data={{
                  columns: ["Column", "Type", "Nulls", "Distinct", "Key candidate"],
                  rows: Object.entries(x.profile.columns).map(([k, col]) => [
                    k,
                    col.type,
                    col.nulls,
                    col.distinct,
                    x.profile.keys.includes(k) ? "Yes" : "—",
                  ]),
                }}
              />
              <div className="notice">Declared key · {x.product.key}</div>
            </>
          ) : tab === "Proposed links" ? (
            <>
              <p>
                The profiler matches column names and checks for missing parents. Inspect the proposed targets
                before accepting a link.
              </p>
              {upstream.length ? (
                <Table
                  data={{
                    columns: ["Field", "Target", "Unmatched", "Adopted"],
                    rows: upstream.map((link) => [
                      link.field,
                      link.target,
                      link.unmatched,
                      x.product.links?.[link.field] === link.target ? "Yes" : "No",
                    ]),
                  }}
                />
              ) : (
                <div className="notice">
                  No candidates by name. A relationship may still need an explicit mapping.
                </div>
              )}
              <Jump onClick={() => go(3)}>See reviewed relationships</Jump>
            </>
          ) : (
            <>
              <p>
                Watermark parses view definitions without running their SQL. The separate Finance journal
                supplies the control total.
              </p>
              {Object.entries(data.profile.views).map(([key, v]) => (
                <details key={key}>
                  <summary>
                    {key} · {v.sources.join(", ")}
                  </summary>
                  <Code language="View definition" text={v.sql} />
                </details>
              ))}
            </>
          )}
        </div>
      </Panel>
    </div>
  );
}

const explanations: Record<string, string> = {
  source:
    "The original table remains available to legacy consumers. Each adoption captures a bounded, key-ordered snapshot.",
  raw: "Raw records the immutable delivery. Its transaction can be committed while publication is still pending.",
  trusted:
    "Trusted removes identical repeats and rejects reserved keys. A failed check stops this delivery before refinement.",
  refined:
    "Refined exposes the agreed shape. A matching publication marker and run ID let consumers read the report.",
};
function Stages({ details: x, go, data }: ProductProps) {
  const [step, choose] = useState(data.live ? "raw" : "refined");
  const layer = need(x.layers[step]),
    [tab, set] = useState("Rows");
  const { value: history } = useQuery("history");
  const commands = history?.commands.filter((c) => c.args.includes(x.name));
  const text = x.files[step + "/transform.sql"];
  return (
    <>
      <Panel>
        <Head actions={<Badge>{data.mode}</Badge>}>Delivery stages</Head>
        <div className="flow">
          {Object.entries(x.layers).map(([stage, info], i) => (
            <React.Fragment key={stage}>
              {i > 0 && <ArrowRight />}
              <button className="stage" aria-pressed={stage === step} onClick={() => choose(stage)}>
                <b>{title(stage)}</b>
                <span>{info.data.rows.length} rows</span>
                <small>{title(info.publication)}</small>
              </button>
            </React.Fragment>
          ))}
        </div>
        <p className="note">{explanations[step]}</p>
      </Panel>
      <Panel>
        <Head actions={<Jump onClick={() => go(3)}>Inspect contract</Jump>}>{layer.dag ?? x.name}</Head>
        <Tabs
          items={["Rows", "Transform", "Checks", "Column lineage", "CLI history"]}
          active={tab}
          change={set}
        />
        {tab === "Rows" ? (
          <Table data={layer.data} />
        ) : tab === "Transform" ? (
          <Code language={text ? "Watermark transform" : "DuckDB read"} text={text ?? layer.data.sql} />
        ) : tab === "Checks" ? (
          <div className="stack">
            {layer.checks.length > 0 ? (
              <>
                <p>{layer.checks.length} checks recorded for this stage.</p>
                <div className="chipList">
                  {layer.checks.map((check) => (
                    <span key={check}>
                      <CheckCircle2 />
                      {check}
                    </span>
                  ))}
                </div>
              </>
            ) : (
              <p>Only the published stages on a live project have execution receipts.</p>
            )}
            <Fields
              values={{
                "Stage committed": layer.committed || "—",
                Release: x.product.release,
                "Run ID": x.product.run,
              }}
            />
          </div>
        ) : tab === "Column lineage" ? (
          layer.parents ? (
            <div className="stack">
              <p>The verifier followed each output field back to the previous stage.</p>
              <Table data={{ columns: ["Column", "Status", "Reads from"], rows: layer.parents }} />
            </div>
          ) : (
            <p>The original source is the start of this trace. Select Raw to see the first column mapping.</p>
          )
        ) : commands?.length ? (
          <Table
            data={{
              columns: ["Command", "Exit", "ms"],
              rows: commands.map((c) => ["watermark " + c.args.join(" "), c.ok ? "Passed" : "Failed", c.ms]),
            }}
          />
        ) : (
          <p className="muted">
            No local CLI history for this product. See the build instructions in the field guide.
          </p>
        )}
      </Panel>
    </>
  );
}

function Contract({ details: x, select, data, go, choose }: ProductProps) {
  const [tab, set] = useState("Relationships");
  const product = x.product;
  const inbound = Object.entries(data.catalog.products).filter(([, p]) =>
    Object.values(p.links ?? {}).includes(x.name),
  );
  const sources = Object.entries(data.catalog.models)
    .filter(([, m]) => m.sources.includes(x.name))
    .map(([k]) => k);
  return (
    <>
      <Panel>
        <Head
          actions={
            <Badge>
              {data.live ? "Confirmed" : "Recorded"} · {product.rows} rows
            </Badge>
          }
        >
          Product contract
        </Head>
        <Fields
          values={{
            "Business identity": product.entity,
            Owner: title(product.owner),
            "Physical table": "refined_" + x.name,
            "Unique key": product.key,
            "Used directly in": sources.map(title).join(", ") || "Referenced through other products",
            Release: product.release,
            Run: product.run,
          }}
        />
      </Panel>
      <Panel>
        <Head actions={<Jump onClick={() => go(4)}>Explore metrics</Jump>}>Contract details</Head>
        <Tabs
          items={["Relationships", "Impact", "Verification", ...Object.keys(x.files)]}
          active={tab}
          change={set}
        />
        {tab === "Relationships" ? (
          <div className="split">
            <div className="stack">
              <h3>Parent keys</h3>
              {Object.entries(product.links ?? {}).map(([field, target]) => (
                <button className="relation" onClick={() => select(target)} key={field}>
                  {field}
                  <ArrowRight />
                  {target}
                </button>
              ))}
              {!product.links && <p className="muted">No declared parent keys.</p>}
            </div>
            <div className="stack">
              <h3>Downstream products</h3>
              {inbound.map(([name, p]) => (
                <button className="relation" onClick={() => select(name)} key={name}>
                  {name}
                  <span>{title(p.owner)}</span>
                </button>
              ))}
              {!inbound.length && <p className="muted">No dependent physical products.</p>}
            </div>
          </div>
        ) : tab === "Impact" ? (
          <Impact
            source={x.name}
            visit={(key) => {
              choose(key);
              go(5);
            }}
          />
        ) : tab === "Verification" ? (
          <div className="stack">
            <p>The deployment verifier ran these checks on an isolated copy of the release.</p>
            <Table
              data={{ columns: ["Acceptance case", "Result"], rows: x.tests.map((name) => [name, "Passed"]) }}
            />
            <Fields values={{ "Lineage fingerprint": x.fingerprint, "Release ID": product.release }} />
          </div>
        ) : (
          <Code language={tab} text={x.files[tab] ?? ""} />
        )}
      </Panel>
    </>
  );
}
