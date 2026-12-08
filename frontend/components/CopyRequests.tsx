"use client";
import { useState } from "react";
import { Disclosure, Pill, useAction } from "@/components/ui";
import { api } from "@/lib/api";
import { fmt, when } from "@/lib/format";
import { useData } from "@/lib/session";

type Exam = { id: number; name: string; closed_at: string | null; series: number | null; level: string; order_no: number };
type Standing = { ordered: number; printed: number; in_store: number; with_sales: number; sold: number; orders: number };
export type CopyRequest = {
  id: number; exam: number; class_name: string; qty: number; schools: string; note: string; status: "pending" | "approved" | "declined" | "withdrawn";
  status_label: string; by: string; by_role: string; created_at: string; approved_qty: number | null; decided_by: string; decided_at: string | null;
  decision_note: string; standing?: Standing; order?: string;
};

const LEVELS = ["B", "M", "T", "P1", "P2", "P3", "P4", "P5", "P6", "P7"];
const PILL: Record<CopyRequest["status"], string> = { pending: "p-fold", approved: "p-ready", declined: "p-bad", withdrawn: "p-done" };

/** One choice per class: a term exam's extra orders are the same class, so it is listed once (its latest order). */
function classes(exams: Exam[]) {
  const seen = new Map<string, Exam>();
  for (const e of exams.filter((x) => !x.closed_at)) {
    const key = e.series ? `s${e.series}-${e.level}` : `e${e.id}`;
    const had = seen.get(key);
    if (!had || e.order_no > had.order_no) seen.set(key, e);
  }
  const order = (e: Exam) => LEVELS.indexOf(e.level);
  return [...seen.values()]
    .sort((a, b) => (b.series ?? 0) - (a.series ?? 0) || order(a) - order(b) || a.name.localeCompare(b.name))
    .map((e) => ({ id: e.id, label: e.name.replace(/ \(order \d+\)$/, "").replace(/ \(more copies \d+\)$/, "") }));
}

/** Sales people and store keepers: ask the manager for more copies of a class, and follow the answer. */
export function RequestMoreCopies({ who }: { who: "sales" | "store" }) {
  const exams = useData<Exam[]>("exams");
  const mine = useData<CopyRequest[]>("copy-requests");
  const { busy, run } = useAction();
  const options = classes(exams.data ?? []);
  const waiting = (mine.data ?? []).filter((r) => r.status === "pending").length;
  return (
    <Disclosure title="Request more copies" icon="plus" defaultOpen={false}
      sub={waiting ? `${waiting} request${waiting > 1 ? "s" : ""} waiting for the manager` : who === "sales" ? "When schools want more than you can get" : "When stock of a class is running low"}>
      <form onSubmit={async (e) => {
        e.preventDefault();
        const form = e.currentTarget;
        const f = new FormData(form);
        const body = { exam: Number(f.get("exam")), qty: Number(f.get("qty")), schools: f.get("schools") || "", note: f.get("note") || "" };
        if (await run(() => api("copy-requests", { body }), "Request sent to the manager")) { form.reset(); mine.reload(); }
      }}>
        <div className="grid2">
          <label>Exam and class<select name="exam" required defaultValue="">
            <option value="" disabled>Choose…</option>
            {options.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}
          </select></label>
          <label>How many more copies<input name="qty" type="number" min={1} max={20000} inputMode="numeric" required /></label>
        </div>
        <div className="grid2">
          <label>For which schools{who === "store" ? " (if known)" : ""}<input name="schools" maxLength={300} placeholder="e.g. Kireka Junior, St Mary's" /></label>
          <label>Note (optional)<input name="note" maxLength={300} placeholder="e.g. they pay cash on delivery" /></label>
        </div>
        <div><button disabled={busy || !options.length}>Send request</button></div>
        <p className="mini" style={{ margin: 0 }}>The manager is alerted. If they approve, the copies go straight to printing, and you are told either way.</p>
      </form>
      {!!mine.data?.length && <ul className="feed">{mine.data.slice(0, 10).map((r) => (
        <li key={r.id}><time>{when(r.created_at)}</time>
          <span className="grow"><b>{fmt(r.qty)}</b> more · {r.class_name} <Pill cls={PILL[r.status]}>{r.status_label}</Pill>
            {r.status === "approved" && r.approved_qty !== r.qty && <span className="mini"> · {fmt(r.approved_qty)} approved</span>}
            {r.decision_note && <><br /><span className="mini">{r.decided_by}: {r.decision_note}</span></>}
            {r.schools && <><br /><span className="mini">For {r.schools}</span></>}</span>
          {r.status === "pending" && <span className="act"><button type="button" className="ghost" disabled={busy}
            onClick={() => run(() => api(`copy-requests/${r.id}/withdraw`, { body: {} }), "Request withdrawn").then(mine.reload)}>Withdraw</button></span>}
        </li>
      ))}</ul>}
    </Disclosure>
  );
}

/** The manager (and the super admin): requests waiting, with how the class stands, to approve or turn down. */
export function CopyRequestsInbox() {
  const reqs = useData<CopyRequest[]>("copy-requests");
  const pending = (reqs.data ?? []).filter((r) => r.status === "pending");
  const recent = (reqs.data ?? []).filter((r) => r.status !== "pending").slice(0, 8);
  if (!reqs.data?.length) return null;
  return (
    <section className="block" id="requests">
      <div className="sectiontitle"><h2>Requests for more copies</h2>{!!pending.length && <span className="count">{pending.length}</span>}</div>
      {pending.length ? <p className="sub">Approving places the extra print order and alerts the printer. You can approve fewer copies than asked.</p>
        : <p className="sub">No request is waiting.</p>}
      {pending.map((r) => <Decide key={r.id} r={r} onDone={reqs.reload} />)}
      {!!recent.length && <ul className="feed">{recent.map((r) => (
        <li key={r.id}><time>{when(r.decided_at || r.created_at)}</time>
          <span className="grow">{r.by}: <b>{fmt(r.qty)}</b> more · {r.class_name} <Pill cls={PILL[r.status]}>{r.status_label}</Pill>
            {r.status === "approved" && <span className="mini"> · {fmt(r.approved_qty)} ordered by {r.decided_by}{r.order ? ` as ${r.order}` : ""}</span>}
            {r.status === "declined" && <span className="mini"> · {r.decided_by}: {r.decision_note}</span>}</span>
        </li>
      ))}</ul>}
    </section>
  );
}

function Decide({ r, onDone }: { r: CopyRequest; onDone: () => void }) {
  const { busy, run } = useAction();
  const [qty, setQty] = useState(String(r.qty));
  const [note, setNote] = useState("");
  const s = r.standing;
  return (
    <div className="ticket">
      <div className="head">
        <div className="t"><h3>{r.class_name}</h3>
          <p className="sub">{r.by} ({r.by_role.toLowerCase()}) · {when(r.created_at)}{r.schools ? ` · for ${r.schools}` : ""}</p></div>
        <div style={{ textAlign: "right" }}><div className="big" style={{ fontSize: "1.3rem" }}>{fmt(r.qty)}</div><div className="mini">more copies asked</div></div>
      </div>
      {r.note && <p className="mini" style={{ margin: 0 }}>Note: {r.note}</p>}
      {s && <p className="mini" style={{ margin: 0 }}>This class so far: ordered <b>{fmt(s.ordered)}</b>{s.orders > 1 ? ` in ${s.orders} orders` : ""} · printed {fmt(s.printed)} · in the store {fmt(s.in_store)} · with sales people {fmt(s.with_sales)} · sold {fmt(s.sold)}</p>}
      <div className="grid2">
        <label>Copies to print<input type="number" min={1} max={20000} inputMode="numeric" value={qty} onChange={(e) => setQty(e.target.value)} /></label>
        <label>Note (needed to turn it down)<input value={note} maxLength={300} onChange={(e) => setNote(e.target.value)} placeholder="e.g. enough copies are with sales people" /></label>
      </div>
      <div className="row">
        <button type="button" disabled={busy || !(Number(qty) > 0)}
          onClick={() => run(() => api(`copy-requests/${r.id}/approve`, { body: { qty: Number(qty), note } }), "Approved: sent to printing").then(onDone)}>
          Approve and print {fmt(Number(qty) || 0)}</button>
        <button type="button" className="danger" disabled={busy || note.trim().length < 3}
          onClick={() => run(() => api(`copy-requests/${r.id}/decline`, { body: { note } }), "Request turned down").then(onDone)}>Turn down</button>
      </div>
    </div>
  );
}
