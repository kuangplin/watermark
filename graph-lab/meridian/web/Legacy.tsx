import { useState } from "react";
import { ArrowUpRight, Box, Coins, Megaphone, Tag } from "lucide-react";
import { useQuery, type Reply } from "./api";
import { Code, Head, Modal, Panel, Pending, Select, Table, Tabs, title, usd } from "./shared";

const teams = ["sales", "merchandising", "marketing", "finance"] as const;
type Team = (typeof teams)[number];
const icons = { sales: Tag, merchandising: Box, marketing: Megaphone, finance: Coins };
const periods = { both: "Both weeks", W1: "Nov 23 – 29", W2: "Nov 30 – Dec 6" };

function Explanation({ team, period, data }: { team: Team; period: string; data: Reply<"legacy"> }) {
  const focus = period === "W1" ? "L1" : "L5";
  const report = data.reports[team];
  const rows = report.sample.rows.filter((r) => r[1] === focus);
  const copy = {
    marketing:
      period === "W1"
        ? [
            "A match by coincidence",
            "Each sale has at most one refund in this cohort. The join happens to preserve the sale grain.",
            "Select both weeks to see how this same calculation fails when L5 has two credits.",
          ]
        : [
            "Two refunds, one sale",
            "Line L5 is counted twice because the same sale joins to two refund records.",
            "The query repeats the $160 charge and the $20 discount, overstating net sales by $140.",
          ],
    sales: [
      "Ticket price before deductions",
      "Sales adds the full ticket price of each item. The dashboard calls this net sales.",
      "Discounts and refunds account for the " + usd(report.gap) + " difference from the journal.",
    ],
    merchandising: [
      "Discounts applied, refunds missing",
      "Merchandising subtracts the discount on each sale line. Credits are recorded in a different system.",
      "Refunds worth " + usd(report.gap) + " are still missing from this period.",
    ],
    finance: [
      "A separate control total",
      "Finance sums signed charges and credits from its own journal. Each refund is recorded exactly once.",
      "The journal uses the original sale date. A later refund can change a prior week.",
    ],
  }[team];
  return (
    <div className="explanation">
      <div>
        <h3>{copy[0]}</h3>
        <p>{copy[1]}</p>
        <p>{copy[2]}</p>
      </div>
      <Table
        compact
        label="Example line"
        data={
          team === "finance"
            ? {
                columns: ["Line", "Sale date", "Net"],
                rows: rows.map((r) => [r[1]!, r[0]!, usd(Number(r[2]))]),
              }
            : {
                columns: ["Line", "Gross", "Discount", "Refund"],
                rows: rows.map((r) => [r[1]!, usd(Number(r[2])), usd(Number(r[3])), usd(Number(r[4]))]),
              }
        }
      />
    </div>
  );
}

function Trace({ first, close }: { first: string; close: () => void }) {
  const [line, set] = useState(first);
  const { value: t, error } = useQuery("trace", { name: line });
  return (
    <Modal title={"Follow line " + line} close={close}>
      <div className="row">
        <span className="muted">Original sale → credits → Finance</span>
        <Select label="Sale line" value={line} items={["L1", "L2", "L3", "L4", "L5", "L6"]} onChange={set} />
      </div>
      {!t ? (
        <Pending error={error} />
      ) : (
        <>
          <h3>1. One purchase</h3>
          <Table data={t.original} />
          <h3>2. The legacy join</h3>
          <p>
            {t.joined.rows.length} matching {t.joined.rows.length === 1 ? "row" : "rows"} after joining the
            credits. The old report adds {usd(t.joined.rows.reduce((sum, r) => sum + Number(r[5]), 0))}.
          </p>
          <Table data={t.joined} />
          <h3>3. Independent journal</h3>
          <Table data={t.entries} unit="USD" />
          <div className="notice">
            Grouping the credits first gives {usd(Number(t.governed.rows[0]?.[1]))} for this sale.
          </div>
          <details>
            <summary>Inspect the compiled query</summary>
            <Code language="DuckDB SQL" text={t.governed.sql} />
          </details>
        </>
      )}
    </Modal>
  );
}

export function Legacy() {
  const [team, pick] = useState<Team>("marketing"),
    [tab, change] = useState("Explanation");
  const [period, when] = useState("both"),
    [trace, setTrace] = useState(false);
  const { value: data, error } = useQuery("legacy", { period });
  if (!data) return <Pending error={error} />;
  const max = Math.max(...teams.map((key) => data.reports[key].value));
  const ratio = (number: number) => (number / max) * 100 + "%";
  const item = data.reports[team],
    Icon = icons[team],
    line = period === "W1" ? "L1" : "L5";
  return (
    <>
      <Panel extra="reportPanel">
        <Head
          actions={
            <Select
              label="Reporting period"
              value={period}
              items={Object.keys(periods)}
              labels={periods}
              onChange={when}
            />
          }
        >
          Reported net sales
        </Head>
        <div className="chart" aria-label="Net sales compared to Finance" role="group">
          <div className="ruler">
            <div style={{ left: ratio(data.control) }}>
              <strong>Ledger {usd(data.control)}</strong>
            </div>
          </div>
          {teams.map((name) => {
            const { value, gap } = data.reports[name],
              TeamIcon = icons[name];
            return (
              <button className="barRow" key={name} aria-pressed={team === name} onClick={() => pick(name)}>
                <span className="team">
                  <TeamIcon />
                  {title(name)}
                </span>
                <span className="barTrack">
                  <span className="barFull" style={{ width: ratio(value) }}>
                    <span className="barBase" style={{ width: ((value - gap) / value) * 100 + "%" }}>
                      {usd(value)}
                    </span>
                    {gap > 0 && <span className="extraBar" />}
                  </span>
                </span>
                <span className={"gap " + (gap ? "badInk" : "goodInk")}>
                  {gap ? "+" + usd(gap) : "Match"}
                </span>
              </button>
            );
          })}
        </div>
      </Panel>
      <Panel extra="inspector">
        <Head
          actions={
            <button className="outline" onClick={() => setTrace(true)}>
              Trace line {line}
              <ArrowUpRight />
            </button>
          }
        >
          <Icon />
          {title(team)}
        </Head>
        <Tabs
          items={["Explanation", "SQL", "Rows", "Query plan"]}
          active={tab}
          change={change}
          label="Report details"
        />
        {tab === "Explanation" ? (
          <Explanation team={team} period={period} data={data} />
        ) : tab === "SQL" ? (
          <Code
            language={team === "finance" ? "finance.duckdb" : "legacy.duckdb"}
            text={
              item.definition +
              "\n\n" +
              item.query.sql +
              "\n\n-- Parameters " +
              JSON.stringify(item.query.params)
            }
          />
        ) : tab === "Rows" ? (
          <Table data={item.sample} unit="USD" />
        ) : (
          <Code language="DuckDB EXPLAIN" wrap={false} text={item.query.plan ?? ""} />
        )}
      </Panel>
      {trace && <Trace first={line} close={() => setTrace(false)} />}
    </>
  );
}
