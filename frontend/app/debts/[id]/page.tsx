"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import { DebtNoteForm, PaymentForm } from "@/components/DebtActions";
import { ReceiptButton, ReceiptDialog } from "@/components/Receipt";
import { DataTable, EmptyCard, ErrorNote, Kpi, Pill, T, useToast } from "@/components/ui";
import { download } from "@/lib/api";
import { fmt, ugx, when } from "@/lib/format";
import { Me, isBoss, useData } from "@/lib/session";
import { Shell } from "@/components/Shell";

type Pay = { date: string; amount: number; method: string; ref: string; by: string; collected_by?: string; when: string; id?: number };
type Sale = { id: number; date: string; exam: string; copies: number; price: number; value: number; paid: number; owes: number; due: string | null;
  overdue_days: number; age_days: number; sold_by: string; note_no: string; note_photo: string | null; serials: string; discount: string;
  confirmation: string; notes: string; payments: Pay[]; status: "Paid" | "Owes" | "Overdue" };
type Statement = {
  school: { id: number; name: string; district: string; contact: string; phone: string; candidates: number; sellers: string[] };
  summary: { sales: number; copies: number; value: number; paid: number; owes: number; overdue: number; oldest_unpaid_days: number;
    last_payment: Pay | null; first_sale: string | null; ageing: { under_30: number; "30_60": number; over_60: number } };
  promise: { date: string; text: string; promised_amount: number | null; promised_date: string; by: string; paid_since: number; state: "Kept" | "Broken" | "Waiting" } | null;
  sales: Sale[]; lines: { date: string; what: string; charge: number; paid: number; balance: number; by: string }[];
  notes: { date: string; text: string; promised_amount: number | null; promised_date: string | null; by: string }[];
  reminders: { date: string; kind: string; amount: number; status: string }[];
  checks: { date: string; kind: string; result: string; note: string; by: string }[];
  only_mine: boolean; as_of: string;
};

const STATUS = { Paid: "p-ready", Owes: "p-fold", Overdue: "p-bad" } as const;
const KIND: Record<string, string> = { before_due: "Friendly reminder", overdue: "Overdue reminder", weekly: "Weekly reminder" };
const waPhone = (p: string) => { const d = p.replace(/\D/g, ""); return d.startsWith("0") && d.length === 10 ? "256" + d.slice(1) : d; };

export default function SchoolAccountPage() {
  return <Shell allow={["owner", "sales"]}>{(me) => <SchoolAccount me={me} />}</Shell>;
}

function SchoolAccount({ me }: { me: Me }) {
  const { id } = useParams<{ id: string }>();
  const st = useData<Statement>(`schools/${id}/statement`);
  const toast = useToast();
  const [open, setOpen] = useState<"" | "pay" | "note">("");
  const [receiptFor, setReceiptFor] = useState<number | null>(null);
  const d = st.data;
  if (!d) return <><ErrorNote error={st.error} />{!st.error && <p className="mini">Loading…</p>}</>;
  const s = d.school, m = d.summary;
  const unpaid = d.sales.filter((x) => x.owes > 0);
  const msg = `Hello ${s.contact || s.name}, this is a reminder that ${s.name} owes UGX ${fmt(m.owes)} for exams supplied. Thank you.`;
  return (
    <>
      <ErrorNote error={st.error} />
      <p className="noprint" style={{ margin: 0 }}><Link href="/debts">← All debts</Link></p>

      <section className="ticket">
        <div className="head">
          <div className="t">
            <div className="no">SCHOOL ACCOUNT · {when(d.as_of).toUpperCase()}</div>
            <h3>{s.name}</h3>
            <p className="sub">{[s.district, s.contact && `Contact: ${s.contact}`, s.phone, s.candidates ? `${fmt(s.candidates)} candidates` : ""].filter(Boolean).join(" · ") || "No contact recorded"}</p>
            {s.sellers.length > 0 && <p className="sub">Sold by {s.sellers.join(", ")}{m.first_sale ? ` · customer since ${when(m.first_sale)}` : ""}</p>}
          </div>
          <div style={{ textAlign: "right" }}>
            <div className="big" style={{ fontSize: "1.6rem", color: m.owes > 0 ? "var(--bad)" : "var(--good)" }}>{fmt(m.owes)}</div>
            <div className="mini">{m.owes > 0 ? "UGX owed" : "Nothing owed"}</div>
          </div>
        </div>
        <div className="row noprint">
          {s.phone && <a className="btnlink" href={`https://wa.me/${waPhone(s.phone)}?text=${encodeURIComponent(msg)}`} target="_blank" rel="noopener">Remind on WhatsApp</a>}
          {s.phone && <a className="ghostlink" href={`tel:${s.phone}`}>Call</a>}
          {unpaid.length > 0 && <button type="button" className="ghost" onClick={() => setOpen((o) => (o === "pay" ? "" : "pay"))}><T>Record payment</T></button>}
          <button type="button" className="ghost" onClick={() => setOpen((o) => (o === "note" ? "" : "note"))}>Add note or promise</button>
          <button type="button" className="ghost" onClick={() => download(`schools/${s.id}/statement/excel/?file=pdf`, `statement-${s.name}.pdf`).catch((e) => toast(e.message))}>Statement PDF</button>
          <button type="button" className="ghost" onClick={() => download(`schools/${s.id}/statement/excel`, `statement-${s.name}.xlsx`).catch((e) => toast(e.message))}>Download Excel</button>
          <button type="button" className="ghost" onClick={() => window.print()}>Print this page</button>
        </div>
        {open === "pay" && <PaymentForm sales={unpaid.map((x) => ({ id: x.id, exam: `${x.exam} · ${when(x.date)}`, owes: x.owes }))}
          onDone={(pid) => { setOpen(""); if (pid) setReceiptFor(pid); st.reload(); }} />}
        {open === "note" && <DebtNoteForm school={s.id} onDone={() => { setOpen(""); st.reload(); }} />}
        {receiptFor && <ReceiptDialog kind="payment" id={receiptFor} onClose={() => setReceiptFor(null)} />}
        {d.only_mine && <p className="mini" style={{ margin: 0 }}>Only your own sales to this school are shown.</p>}
      </section>

      <div className="kpis">
        <Kpi label="Bought (UGX)" value={fmt(m.value)} />
        <Kpi label="Paid (UGX)" value={fmt(m.paid)} />
        <Kpi label="Owes (UGX)" value={fmt(m.owes)} bad={m.owes > 0} />
        <Kpi label="Overdue (UGX)" value={fmt(m.overdue)} bad={m.overdue > 0} />
      </div>
      <p className="mini" style={{ margin: 0 }}>
        {fmt(m.sales)} sale{m.sales === 1 ? "" : "s"} · {fmt(m.copies)} copies
        {" "}· last payment: {m.last_payment ? <b>{ugx(m.last_payment.amount)} on {when(m.last_payment.date)} ({m.last_payment.method})</b> : <b>none yet</b>}
        {m.owes > 0 && <> · oldest unpaid sale: <b>{m.oldest_unpaid_days} days</b> · owed under 30 days {fmt(m.ageing.under_30)}, 30–60 days {fmt(m.ageing["30_60"])}, over 60 days {fmt(m.ageing.over_60)}</>}
      </p>

      {d.promise && (
        <div className="banner" style={d.promise.state === "Broken" ? { background: "var(--bad-soft)", color: "var(--bad)" } : undefined}>
          <b>Promise {d.promise.state === "Kept" ? "kept" : d.promise.state === "Broken" ? "broken" : "made"}:</b>{" "}
          {d.promise.promised_amount ? ugx(d.promise.promised_amount) : "payment"} by {when(d.promise.promised_date)}
          {" "}(“{d.promise.text}”, noted by {d.promise.by} on {when(d.promise.date)}). Paid since then: {ugx(d.promise.paid_since)}.
        </div>
      )}

      <section className="block">
        <h3>Each sale</h3>
        {d.sales.length ? d.sales.map((x) => <SaleCard key={x.id} x={x} boss={isBoss(me)} />) : <EmptyCard icon="receipt">No sales to this school yet.</EmptyCard>}
      </section>

      <section className="block">
        <h3>Statement</h3>
        <p className="mini" style={{ margin: 0 }}>Every sale and payment in date order, with what the school owed after each.</p>
        <DataTable rows={d.lines} rowKey={(x) => `${x.date}-${x.what}-${x.balance}`} empty="Nothing yet."
          columns={[
            { label: "Date", cell: (x) => when(x.date) },
            { label: "What", cell: (x) => x.what },
            { label: "Charged", cell: (x) => (x.charge ? fmt(x.charge) : "") },
            { label: "Paid", cell: (x) => (x.paid ? fmt(x.paid) : "") },
            { label: "Balance", cell: (x) => <b>{fmt(x.balance)}</b> },
            { label: "By", cell: (x) => x.by },
          ]} />
      </section>

      <div className="split">
        <section className="panel"><h3>Notes and promises</h3>
          {d.notes.length ? <ul className="feed">{d.notes.map((n, i) => (
            <li key={i}><time>{when(n.date)}</time><span className="grow">“{n.text}”
              {(n.promised_amount || n.promised_date) && <><br /><b>Promise:</b> {n.promised_amount ? ugx(n.promised_amount) : "payment"}{n.promised_date ? ` by ${when(n.promised_date)}` : ""}</>}
              <br /><span className="mini">Noted by {n.by}</span></span></li>))}</ul>
            : <p className="mini">No notes yet. Write down every promise the school makes.</p>}
        </section>
        {isBoss(me) && <section className="panel"><h3>Reminders and checks</h3>
          {d.reminders.length || d.checks.length ? <ul className="feed">
            {d.reminders.map((r, i) => <li key={"r" + i}><time>{when(r.date)}</time><span className="grow">{KIND[r.kind] ?? "Reminder"} on WhatsApp for {ugx(r.amount)} {r.status === "sent" ? "✓" : <Pill cls="p-bad">failed</Pill>}</span></li>)}
            {d.checks.map((c, i) => <li key={"c" + i}><time>{when(c.date)}</time><span className="grow">{c.kind}{c.result ? `: ${c.result}` : ""}{c.note ? ` · ${c.note}` : ""}<br /><span className="mini">By {c.by}</span></span></li>)}
          </ul> : <p className="mini">No WhatsApp reminders or checks yet.</p>}
        </section>}
      </div>
    </>
  );
}

function SaleCard({ x, boss }: { x: Sale; boss: boolean }) {
  return (
    <div className="ticket">
      <div className="head">
        <div className="t">
          <div className="no">{when(x.date).toUpperCase()}{x.note_no ? ` · DELIVERY NOTE ${x.note_no}` : ""}</div>
          <h3>{x.exam}</h3>
          <p className="sub">{fmt(x.copies)} copies × UGX {fmt(x.price)} = <b>UGX {fmt(x.value)}</b> · sold by {x.sold_by}{x.serials ? ` · serials ${x.serials}` : ""}</p>
        </div>
        <div style={{ textAlign: "right" }}>
          <Pill cls={STATUS[x.status]}>{x.status === "Overdue" ? `Overdue ${x.overdue_days} day${x.overdue_days === 1 ? "" : "s"}` : x.status}</Pill>
          {x.owes > 0 && <div className="big" style={{ fontSize: "1.15rem", color: "var(--bad)", marginTop: 4 }}>{fmt(x.owes)}</div>}
        </div>
      </div>
      <p className="mini" style={{ margin: 0 }}>
        Paid <b>{ugx(x.paid)}</b> of {ugx(x.value)}{x.owes > 0 ? <> · owes <b>{ugx(x.owes)}</b></> : null}
        {x.due ? <> · promised to pay by <b>{when(x.due)}</b></> : x.owes > 0 ? " · no payment date agreed" : null}
        {" "}· {x.age_days} days ago
        {x.confirmation ? <> · school&apos;s SMS reply: <b>{x.confirmation}</b></> : null}
      </p>
      {x.discount && <p className="mini" style={{ margin: 0 }}>Price: {x.discount}</p>}
      {x.notes && <p className="mini" style={{ margin: 0 }}>Sale note: {x.notes}</p>}
      {x.payments.length > 0 ? (
        <DataTable rows={x.payments} rowKey={(p) => `${p.date}-${p.amount}-${p.id ?? "sale"}`} empty=""
          columns={[
            { label: "Paid on", cell: (p) => when(p.date) },
            { label: "Amount", cell: (p) => <b>{fmt(p.amount)}</b> },
            { label: "How", cell: (p) => p.method + (p.ref ? ` · ${p.ref}` : "") },
            { label: "Recorded by", cell: (p) => p.collected_by || p.by },
            { label: "", cell: (p) => (p.id ? <ReceiptButton kind="payment" id={p.id} /> : p.when) },
          ]} />
      ) : <p className="mini" style={{ margin: 0 }}>No payment yet.</p>}
      <div className="row noprint">
        <ReceiptButton kind="invoice" id={x.id} /> <ReceiptButton kind="sale" id={x.id} label="Sale receipt" />
        {boss && x.note_photo && <a className="ghostlink" href={x.note_photo} target="_blank" rel="noopener">Delivery note photo</a>}
      </div>
    </div>
  );
}
