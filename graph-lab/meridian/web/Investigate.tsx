import { useEffect, useState } from "react";
import { ArrowRight, Check, FlaskConical, Play, RotateCcw, Send, Wrench } from "lucide-react";
import { call, type Reply } from "./api";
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
  Table,
  Tabs,
  title,
  usd,
  type PageProps,
} from "./shared";

export function Agent({ data, go }: PageProps) {
  const [q, write] = useState(need(data.examples[0])),
    [answer, show] = useState<Reply<"ask">>();
  const [busy, waiting] = useState(false),
    [error, fail] = useState(""),
    [tab, set] = useState("Tool calls");
  async function run(question: string) {
    write(question);
    show(undefined);
    fail("");
    waiting(true);
    try {
      show(await call("ask", { question }));
      set("Tool calls");
    } catch (e) {
      fail(String(e));
    } finally {
      waiting(false);
    }
  }
  useEffect(() => {
    void run(q);
  }, []);
  const evidence = answer?.evidence;
  const spec = data.catalog.metrics[answer?.intent?.metric ?? ""];
  return (
    <>
      <Panel extra="stack">
        <form
          className="question"
          onSubmit={(e) => {
            e.preventDefault();
            void run(q);
          }}
        >
          <input
            aria-label="Business question"
            required
            maxLength={300}
            value={q}
            onChange={(e) => write(e.target.value)}
            placeholder="Ask about a retail metric"
            disabled={busy}
          />
          <button type="submit" disabled={busy || !q.trim()} className="primary">
            <Send />
            Ask
          </button>
        </form>
        <div className="row">
          <label className="sampleSelect">
            Try{" "}
            <Select
              label="Example question"
              items={["", ...data.examples]}
              labels={{ "": "Choose an example" }}
              onChange={(key) => {
                if (key) void run(key);
              }}
              value=""
              disabled={busy}
            />
          </label>
          <Jump onClick={() => go(9)}>Compare paths</Jump>
        </div>
      </Panel>
      {busy || error ? (
        <Pending error={error} />
      ) : (
        answer && (
          <>
            <Panel extra="stack">
              <Head actions={<Badge ok={answer.status === "Verified"}>{answer.status}</Badge>}>
                {answer.intent ? title(answer.intent.metric) : "Question needs attention"}
              </Head>
              <p>{answer.message}</p>
              {answer.answer && <Table data={answer.answer} unit={spec?.unit} />}
              {answer.drivers && answer.drivers.length > 0 && (
                <>
                  <h3>Contribution to the change</h3>
                  <Table
                    data={{
                      columns: ["Component", "Previous", "Last week", "Net effect"],
                      rows: answer.drivers.map((d) => [
                        title(d.metric),
                        usd(d.previous),
                        usd(d.current),
                        usd(d.effect),
                      ]),
                    }}
                  />
                </>
              )}
              {evidence && (
                <p className="muted small">
                  As of {evidence.asOf} · {evidence.mode}. {evidence.scope}
                </p>
              )}
            </Panel>
            <Panel>
              <Tabs
                active={tab}
                change={set}
                items={answer.intent ? ["Tool calls", "Intent", "Evidence", "Sources"] : ["Tool calls"]}
              />
              {tab === "Tool calls" ? (
                <div className="traceList">
                  {answer.steps.map((step, i) => (
                    <div key={i}>
                      <span>{i + 1}</span>
                      <div>
                        <code>{step.tool}</code>
                        <p>{step.detail}</p>
                        {step.code && (
                          <details>
                            <summary>Inspect query or rule</summary>
                            <Code text={step.code} language={step.tool} />
                          </details>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              ) : tab === "Intent" ? (
                <Code text={JSON.stringify(answer.intent, null, 2)} language="Structured intent" />
              ) : evidence && tab === "Evidence" ? (
                <div className="stack">
                  <Checks items={evidence.checks} />
                  <Fields
                    values={{
                      "Query fingerprint": evidence.queryId,
                      "Control report": evidence.id,
                      "Package revision": evidence.revision,
                    }}
                  />
                </div>
              ) : (
                evidence && (
                  <Table data={{ columns: ["Product", "Owner", "Run"], rows: evidence.lineage.rows }} />
                )
              )}
            </Panel>
          </>
        )
      )}
    </>
  );
}

export function Compare({ go }: PageProps) {
  const [x, set] = useState<Reply<"compare">>(),
    [error, fail] = useState(""),
    [busy, waiting] = useState(false);
  const [tab, select] = useState("Legacy SQL"),
    [fixed, fix] = useState(false);
  async function run() {
    waiting(true);
    fail("");
    try {
      set(await call("compare"));
    } catch (e) {
      fail(String(e));
    } finally {
      waiting(false);
    }
  }
  useEffect(() => {
    void run();
  }, []);
  if (!x || error) return <Pending error={error} />;
  const selected = need(x.runs.find((r) => r.name === tab));
  const corrected = selected === x.runs[0] && fixed;
  const details = corrected ? x.fixed : selected;
  const amount = (rows: typeof details.rows) => rows.reduce((total, row) => total + Number(row[1]), 0);
  const why = [
    "The legacy join awards the full $100 to each event. The receipt is correct and the event totals are wrong.",
    "A sale-line mart preserves one charge per line. The analyst still has to apply the promotion weights.",
    "The metric contract fixes the allocation rule, allowed dimensions and calculation. Both filters are bound parameters.",
    "The planner resolves vocabulary through RDF, executes the governed query and compares graph bindings and financial controls.",
  ];
  return (
    <>
      <Panel extra="stack">
        <Head
          actions={
            <button className="outline" disabled={busy} onClick={run}>
              <Play />
              {busy ? "Running…" : "Run again"}
            </button>
          }
        >
          One loyalty sale
        </Head>
        <p>{x.question}</p>
        <div className="comparison">
          {x.runs.map((r, i) => {
            const changed = i === 0 && fixed;
            return (
              <button key={r.name} aria-pressed={tab === r.name} onClick={() => select(r.name)}>
                <b>{r.name}</b>
                <strong>{usd(changed ? amount(x.fixed.rows) : r.value)}</strong>
                <Badge ok={r.passed || changed}>
                  {changed ? "Corrected" : r.passed ? "Matches" : "Double count"}
                </Badge>
                <small>{changed ? x.fixed.ms : r.ms} ms</small>
              </button>
            );
          })}
        </div>
        <p className="muted small">
          Finance control · {usd(x.control)} on L4. Times measure one local run. The mart took {x.buildMs} ms
          to build separately. The agent time includes verification and recorded Ontop evidence.
        </p>
      </Panel>
      <Panel extra="stack">
        <Head
          actions={
            tab === "Legacy SQL" ? (
              <button className="outline" onClick={() => fix(!fixed)}>
                {fixed ? "Restore legacy SQL" : "Apply allocation weights"}
              </button>
            ) : (
              <Jump onClick={() => go(7)}>Open agent</Jump>
            )
          }
        >
          {tab}
        </Head>
        <p>
          {corrected
            ? "Each event receives its reviewed share. A hand-written query can reconcile when the analyst knows the rule."
            : why[x.runs.indexOf(selected)]}
        </p>
        <Table data={details} unit="USD" />
        <Code
          language={tab === "Graph + agent" ? "SPARQL and SQL" : "DuckDB SQL"}
          text={
            details.sql + (details.params.length ? "\n-- Parameters " + JSON.stringify(details.params) : "")
          }
        />
        {tab === "Dimensional mart" && (
          <details>
            <summary>Build the mart</summary>
            <Code language="DuckDB SQL" text={x.setup} />
          </details>
        )}
      </Panel>
    </>
  );
}

export function Failure({ data }: PageProps) {
  const [scenario, choose] = useState("shift"),
    [prediction, predict] = useState(""),
    [run, show] = useState<Reply<"incident">>();
  const [busy, waiting] = useState(false),
    [error, fail] = useState("");
  const fault = need(data.incidents.find((f) => f.id === scenario));
  function reset(key: string) {
    choose(key);
    predict("");
    show(undefined);
    fail("");
  }
  async function test(repair = false) {
    waiting(true);
    fail("");
    try {
      show(
        await call("incident", {
          name: scenario,
          command: repair ? "repair" : "run",
          prediction,
          proof: run?.proof ?? "",
        }),
      );
    } catch (e) {
      fail(String(e));
    } finally {
      waiting(false);
    }
  }
  return (
    <>
      <Panel extra="stack">
        <Head
          actions={
            <Select
              label="Failure scenario"
              value={scenario}
              items={data.incidents.map((f) => f.id)}
              labels={Object.fromEntries(data.incidents.map((f) => [f.id, f.name]))}
              onChange={reset}
              disabled={busy}
            />
          }
        >
          Choose a failure
        </Head>
        <div className="notice">
          <FlaskConical />
          {fault.hint}
        </div>
        <h3>Which control should catch it?</h3>
        <div className="choices">
          {data.layers.map((layer) => (
            <button
              key={layer}
              className="secondary"
              disabled={busy || !!run}
              aria-pressed={prediction === layer}
              onClick={() => predict(layer)}
            >
              {prediction === layer && <Check />}
              {layer}
            </button>
          ))}
        </div>
        <div className="buttons">
          {!run ? (
            <button className="primary" disabled={!prediction || busy} onClick={() => test()}>
              <Play />
              Run experiment
            </button>
          ) : !run.repaired ? (
            <button className="primary" disabled={busy} onClick={() => test(true)}>
              <Wrench />
              Restore and verify
            </button>
          ) : (
            <button
              className="primary"
              onClick={() =>
                reset(need(data.incidents[(data.incidents.indexOf(fault) + 1) % data.incidents.length]).id)
              }
            >
              Next experiment
              <ArrowRight />
            </button>
          )}
          <button className="secondary" disabled={busy} onClick={() => reset(scenario)}>
            <RotateCcw />
            Reset case
          </button>
        </div>
        {error && <Pending error={error} />}
      </Panel>
      {run && (
        <Panel extra="stack">
          <Head
            actions={
              <Badge ok={run.repaired}>{run.repaired ? "Restored and checked" : "Fault detected"}</Badge>
            }
          >
            {run.layer} control
          </Head>
          <p>
            {run.correct
              ? "Your prediction matched the control."
              : "You chose " + prediction + ". The first check here is " + run.layer.toLowerCase() + "."}{" "}
            {run.fix}
          </p>
          <div className="split">
            {[run.before, run.after].map((result, i) => (
              <div key={i} className="stack">
                <h3>{i ? "Injected failure" : "Baseline"}</h3>
                <p className="muted small">
                  Net sales {result.net === null ? "unavailable" : usd(result.net)} · Finance{" "}
                  {usd(result.ledger)}
                </p>
                <Table data={result} />
              </div>
            ))}
          </div>
          {run.repaired && (
            <div className="notice">
              <Check />A fresh copy passed the original probe. The published database stayed unchanged.
            </div>
          )}
          <Code language="Change and diagnostic" text={run.change + "\n\n" + run.after.detail} />
        </Panel>
      )}
    </>
  );
}
