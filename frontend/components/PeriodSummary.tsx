"use client";
import { useState } from "react";
import { download } from "@/lib/api";
import { fmt } from "@/lib/format";
import { useData } from "@/lib/session";
import { query } from "./SalesReport";
import { useToast } from "./ui";

type Col = { key: string; label: string };
type Summary = { name: string; role: string; period: string; columns: Col[]; rows: Record<string, number | string>[]; totals: Record<string, number>;
  people_columns: Col[]; people: Record<string, number | string>[] };

const PERIODS: [string, string][] = [["today", "Today"], ["week", "This week"], ["month", "This month"], ["last", "Last month"], ["term", "This term"], ["all", "All time"], ["dates", "Choose dates"]];

/** How many copies moved in a period (printed, counted, issued, returned, sold) and the money, one row per class.
 *  Everyone sees their own part; the owner and managers see the whole branch and each sales person. */
export function PeriodSummary({ title = "What moved in a period" }: { title?: string }) {
  const toast = useToast();
  const [kind, setKind] = useState("month");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const q = query(kind, from, to);
  const data = useData<Summary>(`period-summary/${q ? "?" + q : ""}`);
  const s = data.data;
  const get = (file: "pdf" | "xlsx") => download(`period-summary/?${[q, `file=${file}`].filter(Boolean).join("&")}`, `summary-${kind}.${file}`).catch((e) => toast(e.message));
  return (
    <section className="panel periodsum">
      <div className="row" style={{ alignItems: "flex-end", flexWrap: "wrap", gap: 10 }}>
        <h3 className="grow" style={{ margin: 0 }}>{title}</h3>
        <div className="seg chips" role="tablist">
          {PERIODS.map(([k, l]) => <button key={k} type="button" role="tab" aria-selected={kind === k} className={kind === k ? "on" : ""} onClick={() => setKind(k)}>{l}</button>)}
        </div>
      </div>
      {kind === "dates" && (
        <div className="row" style={{ gap: 10, flexWrap: "wrap" }}>
          <label style={{ margin: 0 }}>From<input type="date" value={from} onChange={(e) => setFrom(e.target.value)} /></label>
          <label style={{ margin: 0 }}>To<input type="date" value={to} onChange={(e) => setTo(e.target.value)} /></label>
        </div>
      )}
      {s && (
        <>
          <div className="kpis">
            {s.columns.slice(0, 4).map((c) => <div className="kpi" key={c.key}><span className="mini">{c.label}</span><b>{fmt(s.totals[c.key])}</b></div>)}
          </div>
          <span className="mini">{s.period}. Extra orders of the same class are added together.</span>
          {!s.rows.length ? <p className="mini" style={{ margin: 0 }}>Nothing moved in this period.</p> : (
            <div className="tablewrap"><table className="movetable">
              <thead><tr><th>Exam and class</th>{s.columns.map((c) => <th key={c.key} className="n">{c.label}</th>)}</tr></thead>
              <tbody>{s.rows.map((r) => <tr key={String(r.name)}><td><b>{r.name}</b></td>{s.columns.map((c) => <td key={c.key} className="n">{fmt(Number(r[c.key]))}</td>)}</tr>)}</tbody>
              <tfoot><tr><td>Total</td>{s.columns.map((c) => <td key={c.key} className="n">{fmt(s.totals[c.key])}</td>)}</tr></tfoot>
            </table></div>
          )}
          {!!s.people.length && (
            <div className="tablewrap"><table className="movetable">
              <thead><tr><th>Sales person</th>{s.people_columns.map((c) => <th key={c.key} className="n">{c.label}</th>)}</tr></thead>
              <tbody>{s.people.map((p) => <tr key={String(p.name)}><td><b>{p.name}</b></td>{s.people_columns.map((c) => <td key={c.key} className="n">{fmt(Number(p[c.key]))}</td>)}</tr>)}</tbody>
            </table></div>
          )}
          <div className="row" style={{ gap: 8 }}>
            <button type="button" onClick={() => get("pdf")}>Download PDF</button>
            <button type="button" className="ghost" onClick={() => get("xlsx")}>Excel</button>
          </div>
        </>
      )}
    </section>
  );
}
