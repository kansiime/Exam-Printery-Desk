"use client";
import { useMemo, useState } from "react";
import { Shell } from "@/components/Shell";
import { CancelOrReport, DataTable, Disclosure, ErrorNote, PageHead, Pill, useAction, useToast } from "@/components/ui";
import { Icon } from "@/components/icons";
import { api, branchHeaders, download } from "@/lib/api";
import { fmt, today, ugx, when } from "@/lib/format";
import { type Me, isAdmin, useData } from "@/lib/session";
import { ManagerReportDownload } from "@/components/SalesReport";
import { ReceiptDialog } from "@/components/Receipt";

type Totals = { value: number; collected: number; costs: number; commission: number; profit: number; debt: number; copies: number; schools: number };
type ExamRow = { id: number; name: string; sold: number; value: number; collected: number; debt: number; costs: number; profit: number; closed: boolean };
type SalesRow = { id: number; name: string; schools: number; sold: number; value: number; collected: number; commission_percent: number; commission: number; open_debt: number; overdue_debt: number };
type SchoolRow = { id: number; name: string; district: string; phone: string; value: number; copies: number; debt: number; oldest_debt_days: number; overdue: boolean };
type Report = { totals: Totals; exams: ExamRow[]; best_exams: ExamRow[]; sales: SalesRow[]; top_schools: SchoolRow[]; slow_payers: SchoolRow[]; expenses_by_category: { category: string; amount: number }[]; invoices: InvoiceRow[] };
type InvoiceRow = { id: number; number: string; date: string; school: string; sales: string; exam: string; classes: string; copies: number; total: number; paid: number; balance: number; due: string | null; status: "paid" | "owing" | "overdue" };
type Expense = { id: number; date: string; category: string; category_label: string; amount: number; exam_name: string; note: string };

const iso = (d: Date) => d.toLocaleDateString("en-CA");
function presets() {
  const now = new Date();
  const y = now.getFullYear(), m = now.getMonth();
  return {
    "This month": [iso(new Date(y, m, 1)), iso(now)],
    "Last month": [iso(new Date(y, m - 1, 1)), iso(new Date(y, m, 0))],
    "This year": [iso(new Date(y, 0, 1)), iso(now)],
    "All time": ["", ""],
  } as Record<string, [string, string]>;
}

export default function ReportsPage() {
  return <Shell allow={["owner"]}>{(me) => <Reports me={me} />}</Shell>;
}

function Reports({ me }: { me: Me }) {
  const ranges = useMemo(presets, []);
  const [range, setRange] = useState<[string, string]>(ranges["This month"]);
  const [custom, setCustom] = useState(false);
  const [tab, setTab] = useState<"exams" | "invoices" | "sales" | "schools" | "costs" | "staff">("exams");
  const [from, to] = range;
  const q = [from && `from=${from}`, to && `to=${to}`].filter(Boolean).join("&");
  const rep = useData<Report>(`reports${q ? "?" + q : ""}`);
  const expenses = useData<Expense[]>("expenses");
  const exams = useData<{ id: number; name: string }[]>("exams");
  const toast = useToast();
  const { busy, run } = useAction();
  const d = rep.data;
  const users = useData<{ id: number; role: string; is_active: boolean; first_name: string; last_name: string; username: string }[]>("users");
  const printers = (users.data ?? []).filter((u) => u.role === "printer" && u.is_active)
    .map((u) => ({ id: u.id, name: [u.first_name, u.last_name].filter(Boolean).join(" ") || u.username }));
  const managers = (users.data ?? []).filter((u) => u.role === "manager" && u.is_active)
    .map((u) => ({ id: u.id, name: [u.first_name, u.last_name].filter(Boolean).join(" ") || u.username }));
  const storeKeepers = (users.data ?? []).filter((u) => u.role === "store" && u.is_active)
    .map((u) => ({ id: u.id, name: [u.first_name, u.last_name].filter(Boolean).join(" ") || u.username }));
  const reload = () => { rep.reload(); expenses.reload(); };

  async function downloadExcel(asPdf = false) {
    try {
      const query = [q, asPdf ? "file=pdf" : ""].filter(Boolean).join("&");
      const res = await fetch(`/api/reports/excel/${query ? "?" + query : ""}`, { credentials: "same-origin", headers: branchHeaders() });
      if (!res.ok) throw new Error();
      const blob = await res.blob();
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = `printery-report-${from || "start"}-to-${to || today()}.${asPdf ? "pdf" : "xlsx"}`;
      a.click();
      URL.revokeObjectURL(a.href);
    } catch { toast("Could not download the report. Try again."); }
  }

  const t = d?.totals;
  const preset = Object.entries(ranges).find(([, r]) => r[0] === from && r[1] === to)?.[0] ?? "Custom";
  const spent = (t?.costs ?? 0) + (t?.commission ?? 0);
  const margin = t && t.value > 0 ? Math.round((t.profit / t.value) * 100) : null;
  const collectedPct = t && t.value > 0 ? Math.round((t.collected / t.value) * 100) : null;
  const TABS: [typeof tab, string, number | null][] = [
    ["exams", "Exams", d?.exams.length ?? null], ["invoices", "Invoices", d?.invoices.length ?? null], ["sales", "Sales people", d?.sales.length ?? null],
    ["schools", "Schools", d?.slow_payers.length ?? null], ["costs", "Costs", d?.expenses_by_category.length ?? null], ["staff", "Staff reports", null]];

  return (
    <>
      <ErrorNote error={rep.error} />
      <PageHead title="Reports" sub="Money in, money out and profit for the period you choose. Sales count by the date of the school visit, costs by the date you enter them. Debts are what schools owe today." />

      <section className="rep-bar noprint">
        <div className="seg" role="tablist" aria-label="Period">
          {Object.entries(ranges).map(([label, r]) => (
            <button key={label} type="button" className={preset === label ? "on" : ""} aria-selected={preset === label} onClick={() => { setRange(r); setCustom(false); }}>{label}</button>
          ))}
          <button type="button" className={preset === "Custom" ? "on" : ""} aria-selected={preset === "Custom"} onClick={() => setCustom(true)}>Custom</button>
        </div>
        {(custom || preset === "Custom") && <div className="rep-dates">
          <label>From<input type="date" value={from} onChange={(e) => setRange([e.target.value, to])} /></label>
          <label>To<input type="date" value={to} onChange={(e) => setRange([from, e.target.value])} /></label>
        </div>}
        <div className="rep-export">
          <button type="button" className="ghost" onClick={() => downloadExcel()}>Excel</button>
          <button type="button" className="ghost" onClick={() => downloadExcel(true)}>PDF</button>
          <button type="button" className="ghost" onClick={() => window.print()}>Print</button>
        </div>
      </section>
      <p className="rep-period">{from ? `${when(from)} to ${when(to || today())}` : "Since the start"} · {fmt(t?.copies)} {t?.copies === 1 ? "copy" : "copies"} sold to {fmt(t?.schools)} {t?.schools === 1 ? "school" : "schools"}</p>

      <div className="rep-kpis">
        <div className="rep-kpi"><span className="l">Sales value</span><b>{ugx(t?.value)}</b><span className="mini">what schools were charged</span></div>
        <div className="rep-kpi"><span className="l">Money collected</span><b>{ugx(t?.collected)}</b><span className="mini">{collectedPct != null ? `${collectedPct}% of sales value` : "cash and mobile money"}</span></div>
        <div className="rep-kpi"><span className="l">Costs + commission</span><b>{ugx(spent)}</b><span className="mini">{ugx(t?.costs)} costs · {ugx(t?.commission)} commission</span></div>
        <div className={`rep-kpi hero ${(t?.profit ?? 0) < 0 ? "neg" : ""}`}><span className="l">Profit</span><b>{ugx(t?.profit)}</b><span className="mini">{margin != null ? `${margin}% of sales value` : "sales value − costs − commission"}</span></div>
      </div>

      {t && t.value > 0 && <MoneyFlow t={t} />}

      <div className="seg rep-tabs noprint" role="tablist" aria-label="Report sections">
        {TABS.map(([k, label, n]) => (
          <button key={k} type="button" role="tab" aria-selected={tab === k} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>
            {label}{n ? <span className="tabcount">{n}</span> : null}</button>
        ))}
      </div>

      <div className={`tabpanel ${tab === "exams" ? "on" : ""}`}>
        <section className="block"><h2 className="printonly">Exams</h2>
          <DataTable<ExamRow> rows={d?.exams ?? []} rowKey={(e) => e.id} empty="No sales or costs in this period."
            columns={[
              { label: "Exam", cell: (e) => <><b>{e.name}</b>{e.closed && <> <Pill cls="p-done">Closed</Pill></>}</> },
              { label: "Copies sold", cell: (e) => fmt(e.sold) },
              { label: "Sales value", cell: (e) => fmt(e.value) },
              { label: "Collected", cell: (e) => fmt(e.collected) },
              { label: "Its costs", cell: (e) => fmt(e.costs) },
              { label: "Profit", cell: (e) => <b>{fmt(e.profit)}</b>, bad: (e) => e.profit < 0 },
              { label: "Still owed", cell: (e) => fmt(e.debt), bad: (e) => e.debt > 0 },
            ]} />
          {!!d?.best_exams.length && <div className="rep-rank"><h3>Best-selling</h3>
            <Ranked rows={d.best_exams.map((e) => ({ key: e.id, name: e.name, value: e.value, note: `${fmt(e.sold)} copies` }))} /></div>}
        </section>
      </div>

      <div className={`tabpanel ${tab === "invoices" ? "on" : ""}`}>
        <section className="block"><h2 className="printonly">Invoices</h2>
          <Invoices rows={d?.invoices ?? []} />
        </section>
      </div>

      <div className={`tabpanel ${tab === "sales" ? "on" : ""}`}>
        <section className="block"><h2 className="printonly">Sales people and commission</h2>
          <p className="sub" style={{ margin: 0 }}>Commission = the person&apos;s rate (set on Team) × money they collected in this period.</p>
          <DataTable<SalesRow> rows={d?.sales ?? []} rowKey={(s) => s.id} empty="No sales people yet."
            columns={[
              { label: "Name", cell: (s) => <b>{s.name}</b> },
              { label: "Schools", cell: (s) => fmt(s.schools) },
              { label: "Copies sold", cell: (s) => fmt(s.sold) },
              { label: "Sales value", cell: (s) => fmt(s.value) },
              { label: "Collected", cell: (s) => fmt(s.collected) },
              { label: "Commission", cell: (s) => <>{fmt(s.commission)} <span className="mini">({s.commission_percent}%)</span></> },
              { label: "Debts open", cell: (s) => fmt(s.open_debt), bad: (s) => s.open_debt > 0 },
              { label: "Overdue", cell: (s) => fmt(s.overdue_debt), bad: (s) => s.overdue_debt > 0 },
              { label: "Their report", cell: (s) => <button type="button" className="ghost noprint"
                  onClick={() => download(`sales-report/?${q || "period=all"}&sales=${s.id}&file=pdf`, `sales-report-${s.name}.pdf`).catch((e) => toast(e.message))}>PDF</button> },
            ]} />
        </section>
      </div>

      <div className={`tabpanel ${tab === "schools" ? "on" : ""}`}>
        <div className="split">
          <section className="block"><h3>Top schools</h3>
            {d?.top_schools.length ? <Ranked rows={d.top_schools.map((s) => ({ key: s.id, name: s.name, value: s.value, note: `${fmt(s.copies)} copies${s.district ? " · " + s.district : ""}` }))} />
              : <p className="empty">No sales in this period.</p>}
          </section>
          <section className="block"><h3>Slow payers</h3>
            <DataTable<SchoolRow> rows={d?.slow_payers ?? []} rowKey={(s) => s.id} empty="No school owes money."
              columns={[{ label: "School", cell: (s) => <><b>{s.name}</b> {s.overdue && <Pill cls="p-bad">Overdue</Pill>}<br /><span className="mini">{s.phone}</span></> },
                { label: "Owes", cell: (s) => fmt(s.debt), bad: () => true }, { label: "Oldest", cell: (s) => `${s.oldest_debt_days} days` }]} />
          </section>
        </div>
      </div>

      <div className={`tabpanel ${tab === "costs" ? "on" : ""}`}>
        <section className="block">
          <Disclosure title="Add an expense" sub="Paper, toner, transport, wages, rent… so profit is right" icon="plus" primary>
            <form onSubmit={async (e) => {
              e.preventDefault();
              const form = e.currentTarget, f = new FormData(form);
              if (await run(() => api("expenses", { body: { date: f.get("date"), category: f.get("category"), amount: Number(f.get("amount")), exam: f.get("exam") ? Number(f.get("exam")) : null, note: f.get("note") || "" } }), "Expense recorded")) { form.reset(); reload(); }
            }}>
              <div className="grid3">
                <label>Date<input name="date" type="date" required defaultValue={today()} /></label>
                <label>What for<select name="category">
                  <option value="paper">Paper</option><option value="toner">Toner and ink</option><option value="machine">Copier repair and service</option>
                  <option value="transport">Transport</option><option value="wages">Wages</option><option value="commission">Sales commission (paid)</option>
                  <option value="rent">Rent and power</option><option value="other">Other</option></select></label>
                <label>Amount (UGX)<input name="amount" type="number" min={1} inputMode="numeric" required /></label>
              </div>
              <div className="grid2">
                <label>For one exam? (optional)<select name="exam"><option value="">No, general cost</option>{(exams.data ?? []).map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</select></label>
                <label>Note (optional)<input name="note" placeholder="e.g. 4 reams from Kikuubo" /></label>
              </div>
              <div><button disabled={busy}>Record expense</button></div>
            </form>
          </Disclosure>
          <div className="split">
            <section className="block"><h3>Costs by type</h3>
              {d?.expenses_by_category.length ? <Ranked rows={d.expenses_by_category.map((c) => ({ key: c.category, name: c.category, value: c.amount }))} />
                : <p className="empty">No costs recorded in this period.</p>}
            </section>
            <section className="block"><h3>Latest expenses</h3>
              {(expenses.data ?? []).length ? <ul className="feed">{(expenses.data ?? []).slice(0, 10).map((x) => (
                <li key={x.id}><time>{when(x.date)}</time><span className="grow"><b>{fmt(x.amount)}</b> · {x.category_label}{x.exam_name ? ` · ${x.exam_name}` : ""}{x.note ? ` · ${x.note}` : ""}</span><span className="act noprint"><CancelOrReport type="expense" id={x.id} onDone={reload} /></span></li>
              ))}</ul> : <p className="empty">No expenses yet.</p>}
            </section>
          </div>
        </section>
      </div>

      <div className={`tabpanel noprint ${tab === "staff" ? "on" : ""}`}>
        <div className="staff-reports">
          <StaffCard title={isAdmin(me) ? "Your report" : "Your manager's report"} icon="star"
            text={`Money, where the cash is, debts, each member of staff and today's problems, then what ${isAdmin(me) ? "you" : "you as manager"} did.`}>
            <ManagerReportDownload />
          </StaffCard>
          {isAdmin(me) && managers.length > 0 && <StaffCard title="Branch managers" icon="users" text="Each manager's report for this period.">
            {managers.map((u) => <button key={u.id} type="button" className="ghost" onClick={() => download(`manager-report/?${q || "period=all"}&manager=${u.id}&file=pdf`, `manager-report-${u.name}.pdf`).catch((e) => toast(e.message))}>{u.name}</button>)}
          </StaffCard>}
          {printers.length > 0 && <StaffCard title="Printers" icon="printer" text="Every job with the meter before and after, spoilt sheets, paper used and meter gaps.">
            {printers.map((u) => <button key={u.id} type="button" className="ghost" onClick={() => download(`printer-report/?${q || "period=all"}&printer=${u.id}&file=pdf`, `printer-report-${u.name}.pdf`).catch((e) => toast(e.message))}>{u.name}</button>)}
          </StaffCard>}
          {storeKeepers.length > 0 && <StaffCard title="Store keepers" icon="box" text="Copies counted, issued and taken back, counts that matched, and cash received and handed over.">
            {storeKeepers.map((u) => <button key={u.id} type="button" className="ghost" onClick={() => download(`store-report/?${q || "period=all"}&store=${u.id}&file=pdf`, `store-report-${u.name}.pdf`).catch((e) => toast(e.message))}>{u.name}</button>)}
          </StaffCard>}
          {(d?.sales.length ?? 0) > 0 && <StaffCard title="Sales people" icon="route" text="What each received, sold to each school, collected, handed in and is still owed.">
            {d!.sales.map((s) => <button key={s.id} type="button" className="ghost" onClick={() => download(`sales-report/?${q || "period=all"}&sales=${s.id}&file=pdf`, `sales-report-${s.name}.pdf`).catch((e) => toast(e.message))}>{s.name}</button>)}
          </StaffCard>}
        </div>
        <p className="mini">Each PDF covers the period chosen at the top.</p>
      </div>
    </>
  );
}

/** Where the money went: sales value split into collected and still owed, and into costs, commission and profit. */
function MoneyFlow({ t }: { t: Totals }) {
  const owed = Math.max(0, t.value - t.collected);
  const profit = Math.max(0, t.profit);
  const pct = (x: number) => `${Math.max(0, (x / t.value) * 100)}%`;
  const rows: { title: string; parts: { k: string; label: string; v: number }[] }[] = [
    { title: "Was it paid?", parts: [{ k: "in", label: "Collected", v: Math.min(t.collected, t.value) }, { k: "owed", label: "Still owed", v: owed }] },
    { title: "Where it went", parts: [{ k: "cost", label: "Costs", v: Math.min(t.costs, t.value) }, { k: "comm", label: "Commission", v: Math.min(t.commission, t.value) }, { k: "profit", label: "Profit", v: profit }] },
  ];
  return (
    <section className="panel moneyflow" aria-label="Where the money went">
      {rows.map((r) => (
        <div className="mf-row" key={r.title}>
          <div className="mf-title">{r.title}</div>
          <div className="mf-bar" role="img" aria-label={r.parts.map((p) => `${p.label} ${ugx(p.v)}`).join(", ")}>
            {r.parts.filter((p) => p.v > 0).map((p) => <i key={p.k} className={`mf-${p.k}`} style={{ width: pct(p.v) }} title={`${p.label}: ${ugx(p.v)} (${Math.round((p.v / t.value) * 100)}%)`} />)}
          </div>
          <div className="mf-legend">{r.parts.map((p) => <span key={p.k}><i className={`mf-${p.k}`} />{p.label} <b>{ugx(p.v)}</b></span>)}</div>
        </div>
      ))}
      {t.profit < 0 && <p className="mini" style={{ margin: 0, color: "var(--bad)" }}>Costs and commission are more than sales value: a loss of {ugx(-t.profit)}.</p>}
    </section>
  );
}

/** A ranked list with a bar for each row's share of the top value. */
function Ranked({ rows }: { rows: { key: string | number; name: string; value: number; note?: string }[] }) {
  const top = Math.max(1, ...rows.map((r) => r.value));
  return (
    <ol className="ranked">{rows.map((r, i) => (
      <li key={r.key}>
        <span className="rk">{i + 1}</span>
        <span className="rn"><b>{r.name}</b>{r.note && <span className="mini">{r.note}</span>}<span className="rbar"><i style={{ width: `${(r.value / top) * 100}%` }} /></span></span>
        <span className="rv">{ugx(r.value)}</span>
      </li>
    ))}</ol>
  );
}

function StaffCard({ title, icon, text, children }: { title: string; icon: string; text: string; children: React.ReactNode }) {
  return (
    <div className="panel staffcard">
      <div className="sc-head"><span className="sc-icon"><Icon name={icon} size={18} /></span><div><h3>{title}</h3><p className="mini">{text}</p></div></div>
      <div className="row">{children}</div>
    </div>
  );

}

const INV_STATUS = { paid: ["Paid", "p-done"], owing: ["Owing", "p-print"], overdue: ["Overdue", "p-bad"] } as const;

/** Every invoice in the period (one per school delivery), with what was paid and what is still owed. */
function Invoices({ rows }: { rows: InvoiceRow[] }) {
  const [show, setShow] = useState<"all" | "owing" | "overdue" | "paid">("all");
  const [find, setFind] = useState("");
  const [limit, setLimit] = useState(20);
  const [open, setOpen] = useState<number | null>(null);
  const count = (k: string) => rows.filter((r) => k === "owing" ? r.status !== "paid" : r.status === k).length;
  const list = rows.filter((r) => (show === "all" || (show === "owing" ? r.status !== "paid" : r.status === show))
    && (!find || `${r.school} ${r.number} ${r.sales}`.toLowerCase().includes(find.toLowerCase())));
  const sum = (k: "copies" | "total" | "paid" | "balance") => list.reduce((a, r) => a + r[k], 0);
  return <>
    <div className="row invbar noprint">
      <div className="seg" role="tablist" aria-label="Which invoices">
        {([["all", "All", rows.length], ["owing", "Not fully paid", count("owing")], ["overdue", "Overdue", count("overdue")], ["paid", "Paid", count("paid")]] as const).map(([k, label, n]) => (
          <button key={k} type="button" className={show === k ? "on" : ""} aria-selected={show === k} onClick={() => { setShow(k); setLimit(20); }}>{label}{n ? <span className="tabcount">{n}</span> : null}</button>
        ))}
      </div>
      <input type="search" placeholder="Find a school, invoice or sales person" value={find} onChange={(e) => { setFind(e.target.value); setLimit(20); }} aria-label="Find an invoice" />
    </div>
    {!list.length ? <p className="empty">{rows.length ? "No invoices match." : "No school was given exams in this period."}</p> : <>
      <div className="tablewrap"><table className="movetable invtable">
        <thead><tr>
          <th className="hide-sm">Invoice</th><th>School</th><th className="hide-sm">Classes</th><th className="n hide-sm">Copies</th>
          <th className="n hide-sm">Total</th><th className="n hide-sm">Paid</th><th className="n">Balance</th><th>Status</th>
        </tr></thead>
        <tbody>{list.slice(0, limit).map((r) => (
          <tr key={r.id}>
            <td className="hide-sm"><button type="button" className="linkbtn" onClick={() => setOpen(r.id)} title="Open the invoice">{r.number}</button><div className="muted">{when(r.date)}</div></td>
            <td><b>{r.school}</b><div className="muted">by {r.sales}</div>
              <div className="muted show-sm-block"><button type="button" className="linkbtn" onClick={() => setOpen(r.id)}>{r.number}</button> · {when(r.date)} · {r.classes} · UGX {fmt(r.total)}</div></td>
            <td className="hide-sm">{r.classes}<div className="muted">{r.exam}</div></td>
            <td className="n hide-sm">{fmt(r.copies)}</td>
            <td className="n hide-sm">{fmt(r.total)}</td>
            <td className="n hide-sm">{fmt(r.paid)}</td>
            <td className={`n ${r.balance ? "bad" : ""}`}>{fmt(r.balance)}</td>
            <td><Pill cls={INV_STATUS[r.status][1]}>{INV_STATUS[r.status][0]}</Pill>{r.due && r.balance > 0 && <div className="muted">by {when(r.due)}</div>}</td>
          </tr>
        ))}</tbody>
        <tfoot><tr>
          <td className="hide-sm">{fmt(list.length)} {list.length === 1 ? "invoice" : "invoices"}</td><td><span className="show-sm">{fmt(list.length)} {list.length === 1 ? "invoice" : "invoices"}</span></td><td className="hide-sm" />
          <td className="n hide-sm">{fmt(sum("copies"))}</td><td className="n hide-sm">{fmt(sum("total"))}</td><td className="n hide-sm">{fmt(sum("paid"))}</td>
          <td className={`n ${sum("balance") ? "bad" : ""}`}>{fmt(sum("balance"))}</td><td />
        </tr></tfoot>
      </table></div>
      {list.length > limit && <div className="row noprint"><button type="button" className="ghost" onClick={() => setLimit((n) => n + 40)}>Show more ({fmt(list.length - limit)} left)</button></div>}
    </>}
    {open && <ReceiptDialog kind="invoice" id={open} onClose={() => setOpen(null)} />}
  </>;
}
