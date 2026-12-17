"use client";
import { useState } from "react";
import { Pill, T, useAction } from "@/components/ui";
import { api } from "@/lib/api";
import { fmt, when } from "@/lib/format";
import { useData } from "@/lib/session";

type DisputedReturn = { id: number; exam_name: string; sales_name: string; qty: number; sales_count: number | null; by: string; created_at: string };
type DisputedIssue = { id: number; exam_name: string; sales_name: string; qty: number; sales_count: number | null; by: string; created_at: string };
type Disputed = { id: number; exam: number; exam_name: string; qty: number; printed_qty: number | null; counted_by: string; created_at: string };

/** Owner/manager: store counts that still didn't match the printer's after a recount. Nothing of that exam can be
 *  issued until the right number is decided here. */
export function CountDisputes({ onDone }: { onDone?: () => void }) {
  const list = useData<Disputed[] | { results: Disputed[] }>("receipts?disputed=1");
  const rets = useData<DisputedReturn[] | { results: DisputedReturn[] }>("returns?disputed=1");
  const rows = Array.isArray(list.data) ? list.data : list.data?.results ?? [];
  const iss = useData<DisputedIssue[] | { results: DisputedIssue[] }>("issues?disputed=1");
  const retRows = Array.isArray(rets.data) ? rets.data : rets.data?.results ?? [];
  const issRows = Array.isArray(iss.data) ? iss.data : iss.data?.results ?? [];
  if (!rows.length && !retRows.length && !issRows.length) return null;
  return (
    <section className="block">
      <div className="sectiontitle"><h2>Counts to decide</h2><span className="tabcount">{rows.length + retRows.length + issRows.length}</span></div>
      <p className="mini" style={{ margin: 0 }}>Two people counted the same copies twice and still got different numbers. Nothing moves until you decide the right number. If you are not sure, count them yourself first.</p>
      {rows.map((r) => <Dispute key={r.id} r={r} onDone={() => { list.reload(); onDone?.(); }} />)}
      {retRows.map((r) => <Decide key={"r" + r.id} path={`returns/${r.id}/resolve`} title={r.exam_name} kind="Return disputed"
        meta={`RETURNED ${when(r.created_at).toUpperCase()} BY ${r.sales_name.toUpperCase()}`}
        a={{ label: "Store keeper counted", short: "Store", qty: r.qty }} b={{ label: `${r.sales_name} counted`, short: r.sales_name, qty: r.sales_count }}
        onDone={() => { rets.reload(); onDone?.(); }} />)}
      {issRows.map((r) => <Decide key={"i" + r.id} path={`issues/${r.id}/resolve`} title={r.exam_name} kind="Issue disputed"
        meta={`GIVEN ${when(r.created_at).toUpperCase()}${r.by ? ` BY ${r.by.toUpperCase()}` : ""} TO ${r.sales_name.toUpperCase()}`}
        a={{ label: "Issued", short: "Issued number", qty: r.qty }} b={{ label: `${r.sales_name} counted`, short: r.sales_name, qty: r.sales_count }}
        onDone={() => { iss.reload(); onDone?.(); }} />)}
    </section>
  );
}

function Dispute({ r, onDone }: { r: Disputed; onDone: () => void }) {
  return <Decide path={`receipts/${r.id}/resolve`} title={r.exam_name} kind="Count disputed"
    meta={`COUNTED ${when(r.created_at).toUpperCase()}${r.counted_by ? ` BY ${r.counted_by.toUpperCase()}` : ""}`}
    a={{ label: "Store counted (twice)", short: "Store", qty: r.qty }} b={{ label: "Printer posted", short: "Printer", qty: r.printed_qty }} onDone={onDone} />;
}

type Side = { label: string; short: string; qty: number | null };

/** Two numbers that don't agree, and the owner's decision: one side is right, or their own count. */
function Decide({ path, title, kind, meta, a, b, onDone }: { path: string; title: string; kind: string; meta: string; a: Side; b: Side; onDone: () => void }) {
  const { busy, run } = useAction();
  const [own, setOwn] = useState(false);
  const diff = a.qty != null && b.qty != null ? a.qty - b.qty : 0;
  const decide = (qty: number, note = "") => run(() => api(path, { body: { qty, note } }), `${title}: set to ${fmt(qty)} copies`).then((ok) => { if (ok) onDone(); });
  return (
    <div className="ticket">
      <div className="head"><div className="t"><div className="no">{meta}</div><h3>{title}</h3></div><Pill cls="p-bad">{kind}</Pill></div>
      <div className="dispute-nums">
        <div><span className="mini">{b.label}</span><b>{fmt(b.qty)}</b></div>
        <div><span className="mini">{a.label}</span><b>{fmt(a.qty)}</b></div>
        <div><span className="mini">Difference</span><b className={diff ? "bad" : ""}>{diff > 0 ? "+" : ""}{fmt(diff)}</b></div>
      </div>
      {!own ? (
        <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
          {a.qty != null && <button disabled={busy} onClick={() => decide(a.qty!)}><T>{`${a.short} is right (${fmt(a.qty)})`}</T></button>}
          {b.qty != null && <button className="ghost" disabled={busy} onClick={() => decide(b.qty!)}>{`${b.short} is right (${fmt(b.qty)})`}</button>}
          <button className="ghost" disabled={busy} onClick={() => setOwn(true)}>I counted them myself</button>
        </div>
      ) : (
        <form className="row" style={{ gap: 8, alignItems: "flex-end", flexWrap: "wrap" }} onSubmit={(e) => {
          e.preventDefault();
          const f = new FormData(e.currentTarget);
          decide(Number(f.get("qty")), String(f.get("note") || ""));
        }}>
          <label style={{ flex: "1 1 140px" }}>Copies you counted<input name="qty" type="number" min={0} inputMode="numeric" required /></label>
          <label style={{ flex: "2 1 220px" }}>Note (optional)<input name="note" placeholder="e.g. Counted with Sam on Friday" /></label>
          <button disabled={busy}><T>Save the right number</T></button>
          <button type="button" className="ghost" onClick={() => setOwn(false)}>Back</button>
        </form>
      )}
    </div>
  );
}
