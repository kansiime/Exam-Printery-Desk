"use client";
import Link from "next/link";
import { useState } from "react";
import { ClassSplit, type Split, splitBody } from "@/components/ClassSplit";
import { Shell } from "@/components/Shell";
import { CancelOrReport, DataTable, Disclosure, ErrorNote, Findings, GiveResetCode, Kpi, PageHead, T, useAction } from "@/components/ui";
import { CopyRequestsInbox } from "@/components/CopyRequests";
import { api } from "@/lib/api";
import { fmt, when } from "@/lib/format";
import { Me, needsName, useData } from "@/lib/session";
import { MyDashboard } from "@/components/MyDashboard";
import { CopiesWhere } from "@/components/CopiesWhere";
import { CountDisputes } from "@/components/CountDisputes";
import { ExamsTable, type ExamRow } from "@/components/ExamsTable";

type SalesRow = { id: number; name: string; issued: number; sold: number; returned: number; holding: number; cash_collected: number; handed: number; cash_held: number; debt: number };
type Pending = { id: number; school_name: string; exam_name: string; copies: number; price: number; price_reason: string; sales_name: string; exam: number };
type Correction = { id: number; target_type: string; target_id: number; reason: string; by: string; created_at: string };
type Overview = { kpis: { sold: number; collected: number; debt: number; cash_not_with_owner: number }; exams: ExamRow[]; sales: SalesRow[];
  pending_prices: Pending[]; corrections: Correction[]; findings: { level: string; text: string }[] };


function greeting() {
  const h = new Date().getHours();
  return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
}

export default function OwnerPage() {
  return <Shell allow={["owner"]}>{(me) => <OverviewScreen me={me} />}</Shell>;
}

function OverviewScreen({ me }: { me: Me }) {
  const ov = useData<Overview>("summary/overview");
  const exams = useData<{ id: number; price: number }[]>("exams");
  const { busy, run } = useAction();
  const d = ov.data;
  const priceOf = (id: number) => exams.data?.find((e) => e.id === id)?.price;
  const serious = d?.findings.filter((f) => f.level === "bad").length ?? 0;

  return (
    <>
      <ErrorNote error={ov.error} />
      {needsName(me) && (
        <div className="banner info row"><span className="grow">Add your name so it shows here and on everything you record.</span><Link href="/account">Add my name</Link></div>
      )}
      <MyDashboard extra={!d ? null : serious ? <b className="warnline">{serious} serious warning{serious > 1 ? "s need" : " needs"} your attention.</b> : "Everything adds up. No serious warnings."} />
      <CopiesWhere />


      <Disclosure title="New print order" sub="When a school says its exams are done" icon="plus" primary>
        <NewOrder onDone={ov.reload} />
      </Disclosure>


      <CountDisputes onDone={ov.reload} />
      <CopyRequestsInbox />

      <ResetRequests />

      {!!d?.pending_prices.length && (
        <section className="block">
          <div className="sectiontitle"><h2>Price approvals</h2><span className="count">{d.pending_prices.length}</span></div>
          <p className="sub">These sales were below your set price. If you reject, the school&apos;s debt is worked out at your set price.</p>
          {d.pending_prices.map((v) => (
            <div className="ticket" key={v.id}>
              <div className="head"><div className="t"><h3>{v.school_name}</h3><p className="sub">{v.exam_name} · {fmt(v.copies)} copies by {v.sales_name}</p></div>
                <div style={{ textAlign: "right" }}><div className="big" style={{ fontSize: "1.3rem" }}>{fmt(v.price)}</div><div className="mini">set price {fmt(priceOf(v.exam))}</div></div></div>
              {v.price_reason && <p className="mini" style={{ margin: 0 }}>Reason given: {v.price_reason}</p>}
              <div className="row">
                <button type="button" disabled={busy} onClick={() => run(() => api(`visits/${v.id}/decide-price`, { body: { status: "approved" } }), "Discount approved").then(ov.reload)}>Approve</button>
                <button type="button" className="danger" disabled={busy} onClick={() => run(() => api(`visits/${v.id}/decide-price`, { body: { status: "rejected" } }), "Discount rejected").then(ov.reload)}>Reject</button>
              </div>
            </div>
          ))}
        </section>
      )}

      {!!d?.corrections.length && (
        <section className="block">
          <div className="sectiontitle"><h2>Mistakes reported</h2><span className="count">{d.corrections.length}</span></div>
          {d.corrections.map((c) => (
            <div className="ticket" key={c.id}>
              <p style={{ margin: 0 }}><b>{c.by}</b> says {c.target_type} #{c.target_id} is wrong: “{c.reason}” <span className="mini">· {when(c.created_at)}</span></p>
              <div className="row"><CancelOrReport type={c.target_type} id={c.target_id} onDone={ov.reload} />
                <button type="button" className="ghost" onClick={() => run(() => api(`corrections/${c.id}/dismiss`, { body: {} }), "Dismissed").then(ov.reload)}>Dismiss</button></div>
            </div>
          ))}
        </section>
      )}

      {!!d?.findings.length && (
        <section className="block">
          <div className="sectiontitle"><h2>Needs your attention</h2><span className="count">{d.findings.length}</span><Link href="/owner/fraud">See all</Link></div>
          <Findings items={d.findings.slice(0, 6)} />
        </section>
      )}


      <section className="block">
        <div className="sectiontitle"><h2>Exams</h2></div>
        <p className="sub">Each class from order to cash. Problems are written out in red under the class. “With sales people” counts only copies the sales person has counted and accepted. Tap ⋯ to close or cancel an exam.</p>
        <ExamsTable rows={d?.exams ?? []} onDone={ov.reload} />
      </section>

      <section className="block">
        <div className="sectiontitle"><h2>Sales people</h2></div>
        <p className="sub">Copies issued must equal sold + returned + still held. Cash held is cash collected but not yet handed to the store keeper.</p>
        <DataTable<SalesRow> rows={d?.sales ?? []} rowKey={(s) => s.id} empty="No sales people yet. Add them on the Team screen."
          columns={[
            { label: "Name", cell: (s) => <b>{s.name}</b> },
            { label: "Issued", cell: (s) => fmt(s.issued) },
            { label: "Sold", cell: (s) => fmt(s.sold) },
            { label: "Returned", cell: (s) => fmt(s.returned) },
            { label: "Holding", cell: (s) => fmt(s.holding) },
            { label: "Cash collected", cell: (s) => fmt(s.cash_collected) },
            { label: "Handed in", cell: (s) => fmt(s.handed) },
            { label: "Cash held", cell: (s) => fmt(s.cash_held), bad: (s) => s.cash_held > 0 },
            { label: "Debts", cell: (s) => fmt(s.debt), bad: (s) => s.debt > 0 },
          ]} />
      </section>
    </>
  );
}

function NewOrder({ onDone }: { onDone: () => void }) {
  const { busy, run } = useAction();
  const settings = useData<{ other_price: number | null }[]>("settings");
  const price = settings.data?.length === 1 ? settings.data[0].other_price : null;
  const [split, setSplit] = useState<Split>({});
  return (
    <form onSubmit={async (e) => {
      e.preventDefault();
      const form = e.currentTarget, f = new FormData(form);
      const ok = await run(() => api("exams", { body: {
        name: f.get("name"), ordered_qty: Number(f.get("qty")),
        classes: splitBody(split), numbered: false, note: f.get("note") || "", exam_date: f.get("exam_date") || null,
      } }), "Print order placed");
      if (ok) { form.reset(); setSplit({}); onDone(); }
    }}>
      <label>Exam<input name="name" required placeholder="e.g. S.4 Mock Term 3 – Mathematics" /></label>
      {settings.data && (price
        ? <p className="mini" style={{ margin: 0 }}>Price per copy from <Link href="/owner/settings">Settings</Link>: {fmt(price)} UGX.</p>
        : settings.data.length > 1 ? <div className="banner info">Choose a branch at the top of the screen to order.</div>
        : <div className="banner info">Set the price for other exams in <Link href="/owner/settings">Settings</Link> before ordering.</div>)}
      <div className="grid2">
        <label>Copies to print<input name="qty" type="number" min={1} inputMode="numeric" required placeholder="100" /></label>
        <label>Exam date<input name="exam_date" type="date" /></label>
      </div>
      <ClassSplit value={split} onChange={setSplit} totalName="qty" />
      <label>Note (optional)<input name="note" placeholder="e.g. A4, staple top left" /></label>
      <div><button disabled={busy || !price}><T>Place order</T></button></div>
    </form>
  );
}

type ResetReq = { id: number; user: number; name: string; username: string; phone: string; created_at: string };

function ResetRequests() {
  const reqs = useData<ResetReq[]>("auth/password/requests");
  const { run } = useAction();
  if (!reqs.data?.length) return null;
  return (
    <section className="block">
      <div className="sectiontitle"><h2>Password reset requests</h2><span className="count">{reqs.data.length}</span></div>
      <p className="sub">These people tapped “Forgot your password?”. Create a code and give it to them by WhatsApp, a call or in person. Only do this if you know the request is really from them.</p>
      {reqs.data.map((r) => (
        <div className="ticket" key={r.id}>
          <div className="head" style={{ alignItems: "center" }}>
            <div className="t"><h3>{r.name}</h3><p className="sub">username {r.username}{r.phone ? ` · ${r.phone}` : ""} · asked {when(r.created_at)}</p></div>
            <button type="button" className="ghost" onClick={() => run(() => api(`auth/password/requests/${r.id}/dismiss`, { body: {} }), "Request dismissed").then(reqs.reload)}>Dismiss</button>
          </div>
          <GiveResetCode userId={r.user} />
        </div>
      ))}
    </section>
  );
}
