import { useState, useEffect, useRef, type ReactNode } from "react";
import {
  AlertCircle,
  ArrowRight,
  Check,
  CheckCircle2,
  ChevronDown,
  Copy,
  LoaderCircle,
  X,
} from "lucide-react";
import type { Grid, Overview, Reply } from "./api";

export const journey = [
  "Legacy reports",
  "Warehouse",
  "Pipelines",
  "Data products",
  "Metrics",
  "Knowledge graph",
  "Virtual graph",
  "Agent",
  "Operations",
];
export const pages = [...journey, "Compare paths", "Failure lab", "Migration desk", "Field guide"];
export const slugs = [
  "legacy",
  "warehouse",
  "pipelines",
  "products",
  "metrics",
  "knowledge",
  "virtual",
  "agent",
  "operations",
  "compare",
  "failures",
  "desk",
  "guide",
];
export type PageProps = { data: Overview; go: (index: number) => void };
export type MetricProps = PageProps & { metric: string; choose: (name: string) => void };
export function title(name: string) {
  const text = name.replace(/_/g, " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}
const money = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  minimumFractionDigits: 0,
  maximumFractionDigits: 2,
});
export const usd = (value: number) => money.format(value);
export function format(value: number, unit: string) {
  if (unit === "USD") return usd(value);
  if (unit === "percent") return (value * 100).toLocaleString("en-US", { maximumFractionDigits: 2 }) + "%";
  return value.toLocaleString("en-US", { maximumFractionDigits: 3 }) + (unit === "multiple" ? "×" : "");
}
export function need<T>(item: T | undefined): T {
  if (item === undefined) throw Error("The selected item no longer exists in the catalog.");
  return item;
}
export function Panel({ children, extra = "" }: { children: ReactNode; extra?: string }) {
  return <div className={"panel " + extra}>{children}</div>;
}
export function Head({ children, actions }: { children: ReactNode; actions?: ReactNode }) {
  return (
    <div className="panelHead">
      <h2>{children}</h2>
      {actions}
    </div>
  );
}
export function Pending({ error }: { error?: string }) {
  return (
    <div role={error ? "alert" : "status"} className={"notice " + (error ? "bad" : "")}>
      {error ? <AlertCircle /> : <LoaderCircle className="spin" />}
      {error ?? "Reading local evidence…"}
    </div>
  );
}
export function Badge({ ok = true, children }: { ok?: boolean; children: ReactNode }) {
  return (
    <span className={"badge " + (ok ? "pass" : "hold")}>
      {ok ? <CheckCircle2 size={15} /> : <AlertCircle size={15} />}
      {children}
    </span>
  );
}
export function Select({
  label,
  value,
  items,
  onChange,
  labels,
  disabled = false,
}: {
  label: string;
  value: string;
  items: readonly string[];
  onChange: (key: string) => void;
  labels?: Record<string, string>;
  disabled?: boolean;
}) {
  return (
    <div className="select">
      <select disabled={disabled} aria-label={label} value={value} onChange={(e) => onChange(e.target.value)}>
        {items.map((item) => (
          <option value={item} key={item}>
            {labels?.[item] ?? title(item)}
          </option>
        ))}
      </select>
      <ChevronDown size={17} />
    </div>
  );
}
export function Tabs({
  items,
  active,
  change,
  label = "Details",
}: {
  items: readonly string[];
  active: string;
  change: (item: string) => void;
  label?: string;
}) {
  return (
    <div role="group" aria-label={label} className="tabs">
      {items.map((item) => (
        <button key={item} aria-pressed={active === item} onClick={() => change(item)}>
          {item}
        </button>
      ))}
    </div>
  );
}
export function Code({ text, language, wrap = true }: { text: string; language: string; wrap?: boolean }) {
  const [status, set] = useState("");
  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      set("Copied");
    } catch {
      set("Select text to copy");
    }
    window.setTimeout(() => set(""), 1600);
  }
  return (
    <div className="code">
      <div>
        <span>{language}</span>
        <button aria-label={"Copy " + language} onClick={copy}>
          {status || "Copy"}
          {status === "Copied" ? <Check /> : <Copy />}
        </button>
      </div>
      <pre tabIndex={0} style={{ whiteSpace: wrap ? "pre-wrap" : "pre" }}>
        {text}
      </pre>
    </div>
  );
}
export function Table({
  data,
  unit = "",
  label = "Query result",
  compact = false,
}: {
  data: Grid;
  unit?: string;
  label?: string;
  compact?: boolean;
}) {
  return (
    <div className={"tableWrap" + (compact ? " compact" : "")}>
      <table aria-label={label}>
        <thead>
          <tr>
            {data.columns.map((col, index) => (
              <th key={index} className={typeof data.rows[0]?.[index] === "number" ? "numeric" : ""}>
                {title(col)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {data.rows.map((row, i) => (
            <tr key={i}>
              {row.map((cell, j) => (
                <td key={j} className={typeof cell === "number" ? "numeric" : ""}>
                  {cell === null
                    ? "—"
                    : typeof cell === "number" && unit && j === row.length - 1
                      ? format(cell, unit)
                      : String(cell)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      {data.rows.length === 0 && <p className="muted padded">No matching rows</p>}
    </div>
  );
}
export function Fields({ values }: { values: Record<string, ReactNode> }) {
  return (
    <dl className="fields">
      {Object.entries(values).map(([label, value]) => (
        <div key={label}>
          <dt>{label}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
}
export function Checks({ items }: { items: Reply<"checks">["controls"] }) {
  return (
    <div className="checks">
      {items.map((c) => (
        <div key={c.name}>
          {c.passed ? <CheckCircle2 /> : <AlertCircle className="badInk" />}
          <div>
            <b>{c.name}</b>
            <span>{c.detail}</span>
          </div>
        </div>
      ))}
    </div>
  );
}
export function Jump({ children, onClick }: { children: ReactNode; onClick: () => void }) {
  return (
    <button className="link" onClick={onClick}>
      {children}
      <ArrowRight size={16} />
    </button>
  );
}
export function Modal({ title, close, children }: { title: string; close: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const el = ref.current;
    el?.showModal();
    return () => el?.close();
  }, []);
  return (
    <dialog
      ref={ref}
      aria-label={title}
      onCancel={close}
      onClick={(e) => {
        if (e.target === ref.current) close();
      }}
    >
      <div className="modalBody">
        <div className="panelHead">
          <h2>{title}</h2>
          <button className="icon" aria-label="Close" onClick={close}>
            <X />
          </button>
        </div>
        {children}
      </div>
    </dialog>
  );
}
