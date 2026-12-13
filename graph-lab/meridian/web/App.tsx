import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  ArrowLeftRight,
  ArrowRight,
  BookOpen,
  Database,
  FlaskConical,
  LaptopMinimal,
  Menu,
  RotateCcw,
  X,
} from "lucide-react";
import "@fontsource-variable/inter";
import "./style.css";
import { call, useQuery, type Overview } from "./api";
import { journey, Modal, need, pages, Pending, slugs } from "./shared";
import { Legacy } from "./Legacy";
import { Warehouse } from "./Catalog";
import { Metrics, Knowledge, Virtual } from "./Semantics";
import { Agent, Compare, Failure } from "./Investigate";
import { Desk, Operations, Guide } from "./Operate";

const headers = [
  ["Why don’t the numbers match?", "Four teams report net sales for Nov 23 – Dec 6, 2026."],
  [
    "Explore the warehouse",
    "Inspect the existing tables, candidate keys and reports before changing anything.",
  ],
  ["Follow a delivery", "Trace a source row through raw, trusted and refined stages in Watermark."],
  [
    "Who owns this data?",
    "Inspect each published product, its contract and the relationships other teams rely on.",
  ],
  ["Define a metric once", "Choose a calculation and a valid breakdown. Inspect the SQL that DuckDB runs."],
  [
    "Follow the knowledge graph",
    "Trace a business definition to its owner, dependencies and physical columns.",
  ],
  [
    "See a virtual graph at work",
    "Follow the same question through SPARQL, Ontop and a materialized RDF graph.",
  ],
  ["Ask the retail agent", "Inspect how a deterministic planner goes from business language to evidence."],
  ["Check the evidence", "Reconcile the publication against Finance before moving a consumer."],
  [
    "Compare four paths",
    "One question, four implementations. Find the extra $100 and inspect the correction.",
  ],
  [
    "Break it, then repair it",
    "Predict the failed control. Each experiment runs on an isolated copy of the data.",
  ],
  ["Migration desk", "Rehearse approvals, cutover, retirement and recovery with simulated roles."],
  ["Field guide", "Work through 22 short lessons. Each one includes an exercise and a knowledge check."],
];
const tools = [ArrowLeftRight, FlaskConical, LaptopMinimal];
function route() {
  return Math.max(0, slugs.indexOf(location.hash.split("/")[1] ?? "legacy"));
}
function Logo() {
  return (
    <svg viewBox="0 0 36 36" width="34" height="34" aria-hidden="true" fill="currentColor">
      <path d="M1 9 18 1l17 8-17 8zM1 17.7l5.2-2.6L18 20.7l11.8-5.6 5.2 2.6L18 26zM1 26.5l5.2-2.6L18 29.5l11.8-5.6 5.2 2.6L18 35z" />
    </svg>
  );
}
function App({ data }: { data: Overview }) {
  const [page, setPage] = useState(route),
    [showNav, menu] = useState(false),
    [reset, confirm] = useState(false);
  const [metric, choose] = useState("net_sales"),
    [product, select] = useState("purchases");
  const [busy, working] = useState(false),
    [error, fail] = useState(""),
    [epoch, remount] = useState(0);
  useEffect(() => {
    const onHash = () => {
      setPage(route());
      menu(false);
      window.scrollTo(0, 0);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") menu(false);
    };
    window.addEventListener("hashchange", onHash);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("hashchange", onHash);
      window.removeEventListener("keydown", onKey);
    };
  }, []);
  useEffect(() => {
    document.title = pages[page] + " · Meridian · Watermark";
  }, [page]);
  const go = (index: number) => {
    menu(false);
    location.hash = "meridian/" + need(slugs[index]);
  };
  const props = { data, go, metric, choose, product, select };
  const next = page < 8 ? page + 1 : page === 8 ? 11 : undefined;
  const header = need(headers[page]);
  async function restart() {
    working(true);
    try {
      const state = await call("desk");
      await call("desk", { command: "reset", expected: state.seq });
      localStorage.removeItem("meridian.lessons");
      localStorage.removeItem("meridian.current");
      choose("net_sales");
      select("purchases");
      remount((x) => x + 1);
      confirm(false);
      go(0);
    } catch (e) {
      fail(String(e));
    } finally {
      working(false);
    }
  }
  return (
    <>
      <header className="top">
        <button
          className="menu icon"
          aria-label="Toggle navigation"
          aria-expanded={showNav}
          onClick={() => menu(!showNav)}
        >
          {showNav ? <X /> : <Menu />}
        </button>
        <a
          className="brand"
          aria-label="Watermark workspace"
          href="#watermark"
          onClick={(e) => {
            e.preventDefault();
            location.hash = "watermark";
            location.reload();
          }}
        >
          <Logo />
          Watermark
        </a>
        <span className="company">Meridian Department Stores</span>
        <div className="tools">
          <button onClick={() => go(1)} aria-label="DuckDB warehouse">
            <Database />
            <span>DuckDB</span>
          </button>
          <button onClick={() => go(12)} aria-label="Field guide">
            <BookOpen />
            <span>Field guide</span>
          </button>
          <button
            onClick={() => {
              fail("");
              confirm(true);
            }}
            aria-label="Reset"
          >
            <RotateCcw />
            <span>Reset</span>
          </button>
        </div>
      </header>
      {showNav && <button className="scrim" aria-label="Dismiss navigation" onClick={() => menu(false)} />}
      <nav className={showNav ? "visible" : ""} aria-label="Migration journey">
        <h2>Migration journey</h2>
        <div className="steps">
          {journey.map((item, i) => (
            <button key={item} aria-current={i === page ? "step" : undefined} onClick={() => go(i)}>
              <span>{i}</span>
              {item}
            </button>
          ))}
        </div>
        <div className="toolLinks">
          <h2>Tools</h2>
          {tools.map((Icon, i) => (
            <button key={i} aria-current={i + 9 === page ? "page" : undefined} onClick={() => go(i + 9)}>
              <Icon />
              {pages[i + 9]}
            </button>
          ))}
        </div>
      </nav>
      <main>
        <div className="content">
          <div className="intro">
            <div>
              <h1>{header[0]}</h1>
              <p>{header[1]}</p>
            </div>
            {next !== undefined && (
              <button className="primary next" onClick={() => go(next)}>
                Next<span className="nextName"> · {pages[next]}</span>
                <ArrowRight />
              </button>
            )}
          </div>
          {!data.live && (
            <div className="notice">
              <Database />
              Sample replay · DuckDB runs locally using a captured Watermark package. Ontop results are
              recorded.
            </div>
          )}
          <div className="panels" key={epoch + "-" + page}>
            {page === 0 ? (
              <Legacy />
            ) : page <= 3 ? (
              <Warehouse {...props} page={page} />
            ) : page === 4 ? (
              <Metrics {...props} />
            ) : page === 5 ? (
              <Knowledge {...props} />
            ) : page === 6 ? (
              <Virtual {...props} />
            ) : page === 7 ? (
              <Agent {...props} />
            ) : page === 8 ? (
              <Operations {...props} />
            ) : page === 9 ? (
              <Compare {...props} />
            ) : page === 10 ? (
              <Failure {...props} />
            ) : page === 11 ? (
              <Desk {...props} />
            ) : (
              <Guide {...props} />
            )}
          </div>
        </div>
      </main>
      {reset && (
        <Modal title="Restart this exercise?" close={() => confirm(false)}>
          <p>
            This resets your dashboard routes, policy decisions and lesson progress. The published products
            and migration history stay intact.
          </p>
          {error && <Pending error={error} />}
          <div className="buttons">
            <button className="secondary" disabled={busy} onClick={() => confirm(false)}>
              Cancel
            </button>
            <button className="primary" disabled={busy} onClick={restart}>
              <RotateCcw />
              Reset exercise
            </button>
          </div>
        </Modal>
      )}
    </>
  );
}
function Start() {
  const { value: data, error } = useQuery("overview");
  return data ? <App data={data} /> : <Pending error={error} />;
}
createRoot(document.getElementById("root")!).render(<Start />);
