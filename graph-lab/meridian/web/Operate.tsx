import { useEffect, useState } from "react";
import { ArrowRight, CheckCircle2, ChevronRight, Download, RotateCcw, ShieldCheck } from "lucide-react";
import { call, useQuery, type Reply } from "./api";
import {
  Badge,
  Checks,
  Code,
  Fields,
  Head,
  Jump,
  need,
  Panel,
  Pending,
  Select,
  slugs,
  Table,
  Tabs,
  title,
  usd,
  type PageProps,
} from "./shared";

function Policies({ evidence: e }: { evidence: Reply<"checks"> }) {
  const values = e.sale.map((row, i) => {
    const before = Number(row[1]),
      after = Number(e.posting[i]?.[1]);
    return [String(row[0]), usd(before), usd(after), usd(after - before)];
  });
  return (
    <div className="stack">
      <Table data={{ columns: ["Week", "v1 · Sale date", "v2 · Posting date", "Change"], rows: values }} />
      <p>
        Refund R1 was posted on December 2 for a November 24 purchase. Moving it changes both weeks. The
        two-week total stays the same.
      </p>
      <p className="muted small">
        v2 is a daily settlement model. It supports day and week totals. Category and channel reports still
        require the original sales contract.
      </p>
    </div>
  );
}

export function Operations({ go, data }: PageProps) {
  const { value: x, error } = useQuery("checks");
  const [tab, set] = useState("Reconciliation");
  if (!x) return <Pending error={error} />;
  return (
    <>
      <Panel>
        <Head
          actions={
            <Badge ok={x.passed}>
              {x.controls.filter((c) => c.passed).length} / {x.controls.length} passed
            </Badge>
          }
        >
          Release controls
        </Head>
        <div className="stats">
          {["gross_sales", "discounts", "refunds", "net_sales"].map((k) => (
            <div key={k}>
              <small>{title(k)}</small>
              <b>{usd(need(x.totals[k]))}</b>
            </div>
          ))}
        </div>
        <Checks items={x.controls} />
        <div className="row compactRow">
          <span className="muted small">Data through Dec 6, 2026 · {data.mode}</span>
          <Jump onClick={() => go(11)}>Open migration desk</Jump>
        </div>
      </Panel>
      <Panel>
        <Tabs
          items={["Reconciliation", "Policy impact", "Evidence", "Control SQL"]}
          active={tab}
          change={set}
        />
        {tab === "Reconciliation" ? (
          <div className="stack">
            <p>
              Each combination of sale line, week, channel and category is compared with the independent
              ledger.
            </p>
            <Table
              data={{
                columns: ["Week", "Line", "Channel", "Category", "Product", "Finance"],
                rows: x.actual.rows.map((r, i) => [
                  ...r.slice(0, 4),
                  usd(Number(r[4])),
                  usd(Number(x.expected.rows[i]?.[4])),
                ]),
              }}
            />
          </div>
        ) : tab === "Policy impact" ? (
          <Policies evidence={x} />
        ) : tab === "Evidence" ? (
          <Fields
            values={{
              "Package revision": data.revision,
              "Control fingerprint": x.id,
              Sources: Object.keys(data.catalog.products).length + " products and a separate journal",
              Scope: "Synthetic retail fixture · no production approval",
            }}
          />
        ) : (
          <div className="stack">
            <Code language="Finance ledger" text={x.expected.sql} />
            <Code language="Metric layer" text={x.actual.sql} />
          </div>
        )}
      </Panel>
    </>
  );
}

function download(text: string) {
  const a = document.createElement("a");
  const url = URL.createObjectURL(new Blob([text], { type: "text/markdown;charset=utf-8" }));
  a.href = url;
  a.download = "meridian-review.md";
  a.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
const roles = ["analyst", "engineer", "finance", "steward", "operator", "auditor", "executive"];
export function Desk({ go }: PageProps) {
  const [x, update] = useState<Reply<"desk">>(),
    [busy, working] = useState(false),
    [error, fail] = useState("");
  const [team, select] = useState(""),
    [role, as] = useState("analyst"),
    [tab, set] = useState("Consumer routes");
  const available = x?.consumers.filter((c) => c.route === "legacy").map((c) => c.name) ?? [];
  const consumer = available.includes(team) ? team : (available[0] ?? "");
  async function step(command = "") {
    working(true);
    fail("");
    try {
      const next = await call("desk", { role, team: consumer, command, expected: x?.seq ?? -1 });
      update(next);
      if (command === "propose" || command === "review") set("Policy impact");
      else if (command && tab !== "Decision log") set("Consumer routes");
    } catch (e) {
      fail(String(e));
    } finally {
      working(false);
    }
  }
  useEffect(() => {
    void step();
  }, []);
  if (!x) return <Pending error={error} />;
  return (
    <>
      <Panel extra="stack">
        <Head
          actions={
            <label>
              Act as <Select label="Act as" value={role} onChange={as} items={roles} disabled={busy} />
            </label>
          }
        >
          {x.phase}
        </Head>
        <div className="progress" aria-label={x.state.moved.length + " of 3 dashboards migrated"}>
          {x.consumers.map((c) => (
            <div key={c.name} className={c.route !== "legacy" ? "moved" : ""}>
              <b>{title(c.name)}</b>
              <span>{c.route === "legacy" ? "Legacy view" : "Governed · " + c.route}</span>
            </div>
          ))}
        </div>
        <div className="row">
          <span className="muted small">{x.state.moved.length} of 3 consumers moved · simulated roles</span>
          <Badge ok={x.healthy}>{x.healthy ? "Evidence current" : "Promotion held"}</Badge>
        </div>
        {x.actions.map((action) => {
          const matches = role === action.role;
          return (
            <div className="decision" key={action.id}>
              <div>
                <h3>{action.label}</h3>
                <p>{action.detail}</p>
              </div>
              <div className="buttons">
                {action.id === "switch" && (
                  <Select
                    label="Move dashboard"
                    value={consumer}
                    items={available}
                    onChange={select}
                    disabled={busy}
                  />
                )}
                {matches ? (
                  <button
                    disabled={busy || (!x.healthy && !["rollback", "recheck"].includes(action.id))}
                    className={action.id === "rollback" ? "secondary" : "primary"}
                    onClick={() => step(action.id)}
                  >
                    {action.id === "rollback" ? <RotateCcw /> : <ShieldCheck />}
                    {action.label}
                  </button>
                ) : (
                  <button className="outline" onClick={() => as(action.role)} disabled={busy}>
                    Act as {title(action.role)}
                    <ArrowRight />
                  </button>
                )}
              </div>
            </div>
          );
        })}
        <div className="row">
          <span className="muted small">Review snapshot · {x.seq} decisions</span>
          <button className="link" onClick={() => download(x.markdown)}>
            <Download size={16} />
            Download review
          </button>
        </div>
        {error && (
          <div className="stack">
            <Pending error={error} />
            <Jump onClick={() => step()}>Reload the desk</Jump>
          </div>
        )}
      </Panel>
      <Panel>
        <Tabs
          items={["Consumer routes", "Control checks", "Policy impact", "Decision log"]}
          active={tab}
          change={set}
        />
        {tab === "Consumer routes" ? (
          <div className="stack">
            <div className="desktopRoutes">
              <Table
                data={{
                  columns: ["Dashboard", "Route", "Old W1", "Old W2", "Live W1", "Live W2"],
                  rows: x.consumers.map((c) => [
                    title(c.name),
                    c.route,
                    ...c.legacy.map(usd),
                    ...(c.current?.map(usd) ?? ["Held", "Held"]),
                  ]),
                }}
              />
            </div>
            <div className="mobileRoutes">
              {x.consumers.map((c) => (
                <div key={c.name}>
                  <b>
                    {title(c.name)} · {c.route}
                  </b>
                  <p>Old · {c.legacy.map(usd).join(" → ")}</p>
                  <p>Live · {c.current?.map(usd).join(" → ") ?? "Held"}</p>
                </div>
              ))}
            </div>
            <p className="small muted">
              Sales uses the full ticket price. Merchandising omits refunds. Marketing repeats L5. Finance
              remains the independent control. Each route changes only in this rehearsal.
            </p>
            <Jump onClick={() => go(0)}>Inspect original reports</Jump>
          </div>
        ) : tab === "Control checks" ? (
          <Checks items={x.evidence.controls} />
        ) : tab === "Policy impact" ? (
          <Policies evidence={x.evidence} />
        ) : (
          <div className="stack">
            <div className="row">
              <h3>Recent decisions</h3>
              <span className="muted small">Revision {x.seq}</span>
            </div>
            {!x.events.length && <p>No actions yet. Inventory the reports to start the rehearsal.</p>}
            {x.events.map((ev) => (
              <details key={ev.seq}>
                <summary>
                  #{ev.seq} · {title(ev.action)} {ev.team} · {title(ev.role)}
                </summary>
                <Fields
                  values={{
                    Recorded: new Date(ev.at).toLocaleString(),
                    Evidence: ev.evidence,
                    Previous: ev.previous || "First decision",
                    Fingerprint: ev.digest,
                    Policy: ev.state.policy,
                  }}
                />
              </details>
            ))}
          </div>
        )}
      </Panel>
    </>
  );
}

const progressKey = "meridian.lessons";
function completed(): number[] {
  const saved: unknown = JSON.parse(localStorage.getItem(progressKey) ?? "[]");
  return Array.isArray(saved) ? saved.filter((i: unknown) => typeof i === "number") : [];
}
export function Guide({ go }: PageProps) {
  const { value: x, error } = useQuery("guide");
  const [saved, save] = useState(completed);
  const [current, pick] = useState(() =>
    Math.max(0, Math.min(Number(localStorage.getItem("meridian.current")) || 0, 21)),
  );
  const [choice, answer] = useState(-1);
  if (!x) return <Pending error={error} />;
  const lesson = need(x.lessons[current]);
  function next(index: number) {
    localStorage.setItem("meridian.current", String(index));
    pick(index);
    answer(-1);
  }
  function tryAnswer(index: number) {
    answer(index);
    if (index === lesson.correct && !saved.includes(current)) {
      const all = [...saved, current];
      save(all);
      localStorage.setItem(progressKey, JSON.stringify(all));
    }
  }
  return (
    <div className="master lessons">
      <Panel extra="catalogList">
        <Head>
          Lessons · {saved.length}/{x.lessons.length}
        </Head>
        <div className="scrollList">
          {x.lessons.map((l, i) => (
            <button key={l.title} onClick={() => next(i)} aria-pressed={current === i}>
              <span>{i + 1}</span>
              {l.title}
              {saved.includes(i) && <CheckCircle2 size={15} />}
            </button>
          ))}
        </div>
      </Panel>
      <Panel extra="stack lesson">
        <p className="eyebrow">Lesson {current + 1}</p>
        <h2>{lesson.title}</h2>
        <p>{lesson.concept}</p>
        <div className="exercise">
          <h3>Try it</h3>
          <p>{lesson.try}</p>
          <Jump onClick={() => go(slugs.indexOf(lesson.page))}>Open exercise</Jump>
        </div>
        <h3>{lesson.question}</h3>
        {lesson.choices.map((option, i) => (
          <button className="option" key={i} onClick={() => tryAnswer(i)} aria-pressed={choice === i}>
            <span>{String.fromCharCode(65 + i)}</span>
            {option}
          </button>
        ))}
        {choice >= 0 && (
          <div className={"notice" + (choice === lesson.correct ? "" : " bad")}>
            {choice === lesson.correct
              ? lesson.reason
              : "Try again. Inspect the example and check the grain or policy."}
          </div>
        )}
        <div className="row">
          <button className="secondary" disabled={current === 0} onClick={() => next(current - 1)}>
            Previous
          </button>
          {current < x.lessons.length - 1 ? (
            <button className="primary" onClick={() => next(current + 1)}>
              Next lesson
              <ChevronRight />
            </button>
          ) : (
            <button className="primary" onClick={() => go(11)}>
              Rehearse cutover
              <ArrowRight />
            </button>
          )}
        </div>
      </Panel>
    </div>
  );
}
