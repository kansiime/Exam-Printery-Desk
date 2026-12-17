"use client";
import { Fragment, useState } from "react";
import { CancelOrReport, Pill, useAction } from "@/components/ui";
import { api } from "@/lib/api";
import { fmt, when } from "@/lib/format";
import { rank, split } from "@/components/StockMoves";

export type ExamRow = { id: number; closed: boolean; name: string; ordered_qty: number; price: number; created_at: string; printed: number | null; counted: number | null;
  in_store: number; with_sales: number; to_count?: number; issue_disputed?: number; sold: number; collected: number; debt: number; status: string };

const STATUS_CLS: Record<string, string> = { "To print": "p-print", Printing: "p-print", "At store": "p-fold", Selling: "p-ready", "Sold out": "p-done" };

/** "… · P.7 (order 2)" → "order 2"; extra orders of a class are listed under it. */
const orderNo = (name: string) => name.match(/\(((?:order|more copies) \d+)\)$/)?.[1] ?? "";

/** What is wrong (or still moving) with one exam, in words. */
function notes(e: ExamRow): { bad: boolean; text: string }[] {
  const out: { bad: boolean; text: string }[] = [];
  if (e.printed != null && e.printed < e.ordered_qty) out.push({ bad: true, text: `Only ${fmt(e.printed)} of the ${fmt(e.ordered_qty)} ordered were printed.` });
  if (e.printed != null && e.counted != null && e.counted !== e.printed)
    out.push({ bad: true, text: `The store counted ${fmt(e.counted)}, but ${fmt(e.printed)} were printed (${fmt(Math.abs(e.printed - e.counted))} ${e.counted < e.printed ? "missing" : "extra"}).` });
  if (e.issue_disputed) out.push({ bad: true, text: `${fmt(e.issue_disputed)} copies given out: the counts differ. Decide the right number under “Counts to decide”.` });
  return out;
}

/** The owner's exam table: one block per term exam, a row per class, and problems written out under the row. */
export function ExamsTable({ rows, onDone }: { rows: ExamRow[]; onDone: () => void }) {
  const { busy, run } = useAction();
  const [open, setOpen] = useState<number | null>(null);
  const [onlyProblems, setOnlyProblems] = useState(false);
  if (!rows.length) return <p className="mini">No exams yet. Open “New print order” above to post your first one.</p>;
  const shown = onlyProblems ? rows.filter((e) => notes(e).some((n) => n.bad)) : rows;
  const groups = new Map<string, ExamRow[]>();
  for (const e of shown) { const g = split(e.name).group; groups.set(g, [...(groups.get(g) ?? []), e]); }
  const problems = rows.filter((e) => notes(e).some((n) => n.bad)).length;
  const held = (e: ExamRow) => Math.max(0, e.with_sales - (e.to_count ?? 0) - (e.issue_disputed ?? 0));
  const close = (e: ExamRow) => run(async () => {
    const r = await api<{ in_store: number; with_sales: number }>(`exams/${e.id}/close`, { body: e.closed ? { reopen: true } : {} });
    if (!e.closed && (r.in_store || r.with_sales)) throw new Error(`Closed. Note: ${fmt(r.in_store)} copies still in store and ${fmt(r.with_sales)} with sales people.`);
  }, e.closed ? "Exam reopened" : "Exam closed and locked").then(() => { setOpen(null); onDone(); });
  return (
    <div className="examstable">
      <div className="seg" role="tablist">
        <button type="button" role="tab" aria-selected={!onlyProblems} className={!onlyProblems ? "on" : ""} onClick={() => setOnlyProblems(false)}>All classes</button>
        <button type="button" role="tab" aria-selected={onlyProblems} className={onlyProblems ? "on" : ""} onClick={() => setOnlyProblems(true)}>Problems{problems ? ` (${problems})` : ""}</button>
      </div>
      {onlyProblems && !problems && <p className="mini">No problems. Ordered, printed and store counts all match.</p>}
      {!!shown.length && <div className="tablewrap"><table className="movetable">
        <thead><tr>
          <th>Class</th><th className="n">Ordered</th><th className="n">Printed</th><th className="n">Counted in store</th>
          <th className="n">In store now</th><th className="n">With sales people</th><th className="n">Sold</th><th className="n">Collected (UGX)</th><th className="n">Owed (UGX)</th><th aria-label="Actions" />
        </tr></thead>
        <tbody>
          {[...groups.entries()].map(([g, es]) => [
            <tr key={"g" + g} className="grp"><td colSpan={10}>{g} <span className="mini">· UGX {fmt(es[0].price)} per copy · ordered {when(es[0].created_at)}</span></td></tr>,
            ...es.sort((a, b) => rank(split(a.name).cls) - rank(split(b.name).cls) || a.id - b.id).map((e) => {
              const ns = notes(e);
              const printShort = e.printed != null && e.printed < e.ordered_qty;
              const countOff = e.printed != null && e.counted != null && e.counted !== e.printed;
              return (
                <Fragment key={e.id}>
                  <tr className={ns.some((n) => n.bad) ? "problem" : ""}>
                    <td><b>{split(e.name).cls}</b>{orderNo(e.name) && <span className="mini"> · {orderNo(e.name)}</span>} <Pill cls={e.closed ? "p-done" : STATUS_CLS[e.status] ?? "p-done"}>{e.closed ? "Closed" : e.status}</Pill></td>
                    <td className="n">{fmt(e.ordered_qty)}</td>
                    <td className={`n ${printShort ? "bad" : ""}`}>{e.printed == null ? "—" : fmt(e.printed)}</td>
                    <td className={`n ${countOff ? "bad" : ""}`}>{e.counted == null ? "—" : fmt(e.counted)}</td>
                    <td className="n">{e.counted == null ? "—" : fmt(e.in_store)}</td>
                    <td className="n">{fmt(held(e))}{!!e.to_count && <div className="mini">+{fmt(e.to_count)} still being counted</div>}</td>
                    <td className="n">{fmt(e.sold)}</td>
                    <td className="n">{fmt(e.collected)}</td>
                    <td className={`n ${e.debt > 0 ? "bad" : ""}`}>{fmt(e.debt)}</td>
                    <td className="n"><button type="button" className="ghost more" aria-expanded={open === e.id} aria-label={`More for ${e.name}`} onClick={() => setOpen(open === e.id ? null : e.id)}>⋯</button></td>
                  </tr>
                  {(ns.length > 0 || open === e.id) && (
                    <tr className="noterow"><td colSpan={10}>
                      {ns.map((n, i) => <div key={i} className={n.bad ? "badtext" : "mini"}>{n.bad ? "⚠ " : ""}{n.text}</div>)}
                      {open === e.id && <div className="row" style={{ gap: 8, marginTop: 6, flexWrap: "wrap" }}>
                        <button type="button" className="ghost" disabled={busy} onClick={() => close(e)}>{e.closed ? "Reopen exam" : "Close exam"}</button>
                        {!e.closed && <CancelOrReport type="exam" id={e.id} onDone={onDone} />}
                      </div>}
                    </td></tr>
                  )}
                </Fragment>
              );
            }),
          ])}
        </tbody>
      </table></div>}
    </div>
  );
}
