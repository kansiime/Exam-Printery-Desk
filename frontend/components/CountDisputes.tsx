"use client";
import { useState } from "react";
import { Pill, T, useAction } from "@/components/ui";
import { api } from "@/lib/api";
import { fmt, when } from "@/lib/format";
import { useData } from "@/lib/session";

type Disputed = { id: number; exam: number; exam_name: string; qty: number; printed_qty: number | null; counted_by: string; created_at: string };

/** Owner/manager: store counts that still didn't match the printer's after a recount. Nothing of that exam can be
 *  issued until the right number is decided here. */
export function CountDisputes({ onDone }: { onDone?: () => void }) {
  const list = useData<Disputed[] | { results: Disputed[] }>("receipts?disputed=1");
  const rows = Array.isArray(list.data) ? list.data : list.data?.results ?? [];
  if (!rows.length) return null;
  return (
    <section className="block">
      <div className="sectiontitle"><h2>Counts to decide</h2><span className="tabcount">{rows.length}</span></div>
      <p className="mini" style={{ margin: 0 }}>The store counted twice and still got a different number from the printer. No copies of these exams can be issued until you decide the right number. If you are not sure, count them yourself first.</p>
      {rows.map((r) => <Dispute key={r.id} r={r} onDone={() => { list.reload(); onDone?.(); }} />)}
    </section>
  );
}

function Dispute({ r, onDone }: { r: Disputed; onDone: () => void }) {
  const { busy, run } = useAction();
  const [own, setOwn] = useState(false);
  const diff = r.printed_qty != null ? r.qty - r.printed_qty : 0;
  const decide = (qty: number, note = "") => run(() => api(`receipts/${r.id}/resolve`, { body: { qty, note } }), `${r.exam_name}: set to ${fmt(qty)} copies`).then((ok) => { if (ok) onDone(); });
  return (
    <div className="ticket">
      <div className="head"><div className="t"><div className="no">COUNTED {when(r.created_at).toUpperCase()}{r.counted_by ? ` BY ${r.counted_by.toUpperCase()}` : ""}</div><h3>{r.exam_name}</h3></div><Pill cls="p-bad">Count disputed</Pill></div>
      <div className="dispute-nums">
        <div><span className="mini">Printer posted</span><b>{fmt(r.printed_qty)}</b></div>
        <div><span className="mini">Store counted (twice)</span><b>{fmt(r.qty)}</b></div>
        <div><span className="mini">Difference</span><b className={diff ? "bad" : ""}>{diff > 0 ? "+" : ""}{fmt(diff)}</b></div>
      </div>
      {!own ? (
        <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
          <button disabled={busy} onClick={() => decide(r.qty)}><T>{`Store is right (${fmt(r.qty)})`}</T></button>
          {r.printed_qty != null && <button className="ghost" disabled={busy} onClick={() => decide(r.printed_qty!)}>Printer is right ({fmt(r.printed_qty)})</button>}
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
