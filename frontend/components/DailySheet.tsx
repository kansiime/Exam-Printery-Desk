"use client";
import { useState } from "react";
import { download } from "@/lib/api";
import { fmt } from "@/lib/format";
import { useData } from "@/lib/session";
import { ErrorNote, useToast } from "./ui";

type Sheet = {
  measure: string; title: string; note: string; dates: string[]; period: string;
  rows: { name: string; days: number[]; total: number; price: number; amount: number }[];
  totals: { days: number[]; total: number; amount: number };
  measures: { key: string; label: string }[]; series: { id: number; title: string }[]; series_id: number | null;
};

const iso = (d: Date) => d.toLocaleDateString("en-CA");
function periods(): [string, string][] {
  const now = new Date(), y = now.getFullYear(), m = now.getMonth();
  return [["All time", "period=all"], ["This month", `from=${iso(new Date(y, m, 1))}&to=${iso(now)}`],
    ["Last month", `from=${iso(new Date(y, m - 1, 1))}&to=${iso(new Date(y, m, 0))}`], ["This year", `from=${iso(new Date(y, 0, 1))}&to=${iso(now)}`]];
}
const day = (s: string) => { const d = new Date(s + "T00:00:00"); return { d: d.getDate(), m: d.toLocaleDateString("en-GB", { month: "short" }) }; };

/** The day-by-day sheet, like the paper one: classes down the side, a column for every date, then total, price and amount.
 *  Choose the term exam, what to show (ordered, printed, counted, given out, sold, returned) and the period. */
export function DailySheet({ intro, q }: { intro?: string; q?: string }) {
  const toast = useToast();
  const all = periods();
  const [measure, setMeasure] = useState("");
  const [series, setSeries] = useState<string>("");
  const [per, setPer] = useState(0);
  const [busy, setBusy] = useState<"pdf" | "xlsx" | null>(null);
  const base = [series ? `series=${series}` : "", q ?? all[per][1]].filter(Boolean).join("&");
  const data = useData<Sheet>(`reports/daily?${[base, measure && `measure=${measure}`].filter(Boolean).join("&")}`);
  const d = data.data;
  const get = async (f: "pdf" | "xlsx") => {
    setBusy(f);
    await download(`reports/daily/?${base}&file=${f}`, `day-by-day.${f}`).catch((e) => toast(e.message));
    setBusy(null);
  };
  return (
    <section className="panel daily">
      <div className="replib-head"><h3>Day by day</h3><span className="mini">{intro ?? "Classes down the side, a column for every date, then total, price and amount"}</span></div>
      <ErrorNote error={data.error} />
      <div className="daily-controls">
        <label>Term exam<select value={series} onChange={(e) => setSeries(e.target.value)}>
          <option value="">All exams</option>
          {(d?.series ?? []).map((s) => <option key={s.id} value={s.id}>{s.title}</option>)}
        </select></label>
        {q === undefined && <div className="seg" role="tablist" aria-label="Period">
          {all.map(([l], i) => <button key={l} type="button" className={per === i ? "on" : ""} aria-selected={per === i} onClick={() => setPer(i)}>{l}</button>)}
        </div>}
      </div>
      {d && d.measures.length > 1 && <div className="seg daily-measures" role="tablist" aria-label="What to show">
        {d.measures.map((m) => <button key={m.key} type="button" className={d.measure === m.key ? "on" : ""} aria-selected={d.measure === m.key} onClick={() => setMeasure(m.key)}>{m.label}</button>)}
      </div>}
      {d && <p className="sub" style={{ margin: 0 }}><b>{d.title}</b>: {d.note} {d.period}.</p>}
      {d && (!d.rows.length ? <p className="empty">Nothing {d.title.toLowerCase()} in this period.</p> :
        <div className="tablewrap"><table className="movetable dailytable">
          <thead>
            <tr><th className="cls">Class</th>{d.dates.map((s) => { const x = day(s); return <th key={s} className="n dt"><span>{x.d}</span>{x.m}</th>; })}
              <th className="n tot">Total</th><th className="n">Price</th><th className="n">Amount (UGX)</th></tr>
          </thead>
          <tbody>{d.rows.map((r) => (
            <tr key={r.name}><td className="cls"><b>{r.name}</b></td>
              {r.days.map((n, i) => <td key={d.dates[i]} className={`n ${n ? "" : "nil"}`}>{n ? fmt(n) : "–"}</td>)}
              <td className="n tot"><b>{fmt(r.total)}</b></td><td className="n">{fmt(r.price)}</td><td className="n"><b>{fmt(r.amount)}</b></td></tr>
          ))}</tbody>
          <tfoot><tr><td className="cls">Total</td>{d.totals.days.map((n, i) => <td key={d.dates[i]} className="n">{fmt(n)}</td>)}
            <td className="n tot">{fmt(d.totals.total)}</td><td /><td className="n">{fmt(d.totals.amount)}</td></tr></tfoot>
        </table></div>)}
      <div className="row">
        <button type="button" disabled={!!busy} onClick={() => get("pdf")}>{busy === "pdf" ? "Making…" : "PDF"}</button>
        <button type="button" className="ghost" disabled={!!busy} onClick={() => get("xlsx")}>{busy === "xlsx" ? "Making…" : "Excel"}</button>
        <span className="mini">{d && d.measures.length > 1 ? `One file with every sheet: ${d.measures.map((m) => m.label.toLowerCase()).join(", ")}.` : "The sheet as a file to print or share."}</span>
      </div>
    </section>
  );
}
