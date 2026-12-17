"use client";
import { useState } from "react";
import Link from "next/link";
import { download } from "@/lib/api";
import { type Me, isAdmin, useData } from "@/lib/session";
import { Icon } from "./icons";
import { useToast } from "./ui";

type Person = { id: number; name: string };
type Choice = { value: string; label: string };
type Fmt = "pdf" | "xlsx";
export type Report = {
  title: string; text: string; icon: string; when: "period" | "today" | "other";
  choose?: { label: string; options: Choice[]; empty: string };
  path: (fmt: Fmt, picked: string) => string; file: string;
};

/** Every report the owner can make, in one place: pick a report, (sometimes) a person, school or exam, then PDF or Excel.
 *  Reports marked "period" use the period chosen at the top of the page. */
export function ReportLibrary({ me, q, periodLabel, sales, store, printers, managers }: {
  me: Me; q: string; periodLabel: string; sales: Person[]; store: Person[]; printers: Person[]; managers: Person[];
}) {
  const series = useData<{ id: number; title: string; year: number }[]>("series");
  const schools = useData<{ id: number; name: string; district: string }[]>("schools");
  const printed = useData<{ terms: { year: number; term: number; title: string }[] }>("printed");
  const per = q || "period=all";
  const ppl = (list: Person[]) => list.map((p) => ({ value: String(p.id), label: p.name }));
  const years = [...new Set((series.data ?? []).map((s) => s.year))].sort((a, b) => b - a);

  const groups: { title: string; sub: string; reports: Report[] }[] = [
    { title: "Money and sales", sub: "What was sold, billed and collected", reports: [
      { title: "Business report", icon: "coins", when: "period", file: "business-report",
        text: "Sales value, money collected, costs, commission and profit; each exam, sales person, sale, invoice, debt payment and expense.",
        path: (f) => `reports/excel/?${q}${f === "pdf" ? "&file=pdf" : ""}` },
      { title: "Invoices", icon: "receipt", when: "period", file: "invoices",
        text: "Every invoice given to schools, with what was paid and what is owed, totalled by school and by sales person.",
        path: (f) => `reports/invoices/?${q}${f === "pdf" ? "&file=pdf" : ""}` },
      { title: "Cash", icon: "coins", when: "period", file: "cash",
        text: "Where the cash is now: with each sales person, with each store keeper, waiting for you to confirm; then every cash hand-over in the period.",
        path: (f) => `reports/cash/?${q}${f === "pdf" ? "&file=pdf" : ""}` },
      { title: "Checks and problems", icon: "shield", when: "today", file: "checks",
        text: "What needs a look: problems the checks found, counts that still differ, sales below price waiting for approval, and paper used.",
        path: (f) => `reports/checks/${f === "pdf" ? "?file=pdf" : ""}` },
      { title: "Printed, issued and sold", icon: "chart", when: "period", file: "summary",
        text: "Each print order with its date, then class by class: ordered, printed, counted, issued, returned and sold, and each sales person.",
        path: (f) => `period-summary/?${per}&file=${f}` },
    ] },
    { title: "Schools and debts", sub: "Who buys, who owes and for how long", reports: [
      { title: "Debts by age", icon: "alert", when: "today", file: "debts",
        text: "Every school that owes, split into 0–30, 31–60, 61–90 and over 90 days, overdue amounts, per sales person and each unpaid invoice.",
        path: (f) => `reports/debts/${f === "pdf" ? "?file=pdf" : ""}` },
      { title: "School list", icon: "school", when: "period", file: "schools",
        text: "Every school with contacts, who serves it, what it bought in the period and all time, what it owes, and schools that stopped buying.",
        path: (f) => `reports/schools/?${q}${f === "pdf" ? "&file=pdf" : ""}` },
      { title: "School statement", icon: "user", when: "other", file: "statement",
        text: "One school's account: every delivery, payment and balance, ready to send to the school.",
        choose: { label: "School", empty: "No schools yet", options: (schools.data ?? []).map((s) => ({ value: String(s.id), label: s.name + (s.district ? ` · ${s.district}` : "") })) },
        path: (f, id) => `schools/${id}/statement/excel/${f === "pdf" ? "?file=pdf" : ""}` },
    ] },
    { title: "Stock and printing", sub: "Copies printed, in the store and with sales people", reports: [
      { title: "Stock on hand", icon: "box", when: "today", file: "stock",
        text: "Copies in the store and with each sales person right now, class by class, with their value if sold.",
        path: (f) => `reports/stock/${f === "pdf" ? "?file=pdf" : ""}` },
      { title: "Waiting to print", icon: "printer", when: "today", file: "waiting-to-print",
        text: "Print orders not yet printed, oldest first, with copies, pages and about how much paper they need.",
        path: (f) => `reports/waiting-print/${f === "pdf" ? "?file=pdf" : ""}` },
      { title: "Copies given to sales people", icon: "route", when: "period", file: "given-out",
        text: "What the store gave each sales person and took back, class by class, and every hand-over with where it is now.",
        path: (f) => `reports/given-out/?${q}${f === "pdf" ? "&file=pdf" : ""}` },
      { title: "Copies a sales person holds", icon: "user", when: "today", file: "copies",
        text: "One sales person's copies: received, handed back, sold and still held, with the value still to sell.",
        choose: { label: "Sales person", empty: "No sales people", options: ppl(sales) },
        path: (f, id) => `reports/my-copies/?sales=${id}&${q}${f === "pdf" ? "&file=pdf" : ""}` },
      { title: "Term exam workbook", icon: "grid", when: "other", file: "term-exam",
        text: "One term exam from order to cash: printing, store, sales, schools and debts, class by class.",
        choose: { label: "Term exam", empty: "No term exams yet", options: (series.data ?? []).map((s) => ({ value: String(s.id), label: s.title })) },
        path: (f, id) => `series/${id}/excel/${f === "pdf" ? "?file=pdf" : ""}` },
      { title: "Class sheet", icon: "check", when: "other", file: "class-sheet",
        text: "One term exam class by class, with sales and the steps each copy went through.",
        choose: { label: "Term exam", empty: "No term exams yet", options: (series.data ?? []).map((s) => ({ value: String(s.id), label: s.title })) },
        path: (f, id) => `class-sheet/excel/?series=${id}${f === "pdf" ? "&file=pdf" : ""}` },
      { title: "Printing in a term", icon: "printer", when: "other", file: "printing",
        text: "Everything printed in a school term: term exams, other orders and copier jobs, pages, paper and spoilt sheets.",
        choose: { label: "Term", empty: "Nothing printed yet", options: (printed.data?.terms ?? []).map((t) => ({ value: `year=${t.year}&term=${t.term}`, label: t.title })) },
        path: (f, v) => `printed/excel/?${v}${f === "pdf" ? "&file=pdf" : ""}` },
      { title: "Term exams compared", icon: "chart", when: "other", file: "term-exams",
        text: "Every exam round side by side, class by class, to compare terms and years.",
        choose: { label: "Year", empty: "", options: [{ value: "", label: "All years" }, ...years.map((y) => ({ value: String(y), label: String(y) }))] },
        path: (f, y) => `series-excel/?${y ? `year=${y}&` : ""}${f === "pdf" ? "file=pdf" : ""}` },
    ] },
    { title: "Staff", sub: "Each person's own report for the period", reports: [
      { title: isAdmin(me) ? "Your report" : "Your manager's report", icon: "star", when: "period", file: "manager-report",
        text: "Money, where the cash is, debts, each member of staff and today's problems, then what was done.",
        path: (f) => `manager-report/?${per}&file=${f}` },
      ...(isAdmin(me) && managers.length ? [{ title: "Branch manager", icon: "users", when: "period" as const, file: "manager-report",
        text: "A manager's report for the period.", choose: { label: "Manager", empty: "", options: ppl(managers) },
        path: (f: Fmt, id: string) => `manager-report/?${per}&manager=${id}&file=${f}` }] : []),
      { title: "Sales person", icon: "route", when: "period", file: "sales-report",
        text: "What they received, sold to each school, collected, handed in and are still owed.",
        choose: { label: "Sales person", empty: "No sales people", options: ppl(sales) },
        path: (f, id) => `sales-report/?${per}&sales=${id}&file=${f}` },
      { title: "Store keeper", icon: "box", when: "period", file: "store-report",
        text: "Copies counted, issued and taken back, counts that matched, and cash received and handed over.",
        choose: { label: "Store keeper", empty: "No store keepers", options: ppl(store) },
        path: (f, id) => `store-report/?${per}&store=${id}&file=${f}` },
      { title: "Printer", icon: "printer", when: "period", file: "printer-report",
        text: "Every job with the meter before and after, spoilt sheets, paper used and meter gaps.",
        choose: { label: "Printer", empty: "No printers", options: ppl(printers) },
        path: (f, id) => `printer-report/?${per}&printer=${id}&file=${f}` },
    ] },
  ];

  return (
    <div className="replib">
      <p className="sub" style={{ margin: 0 }}>Choose a report, then PDF to print or share, or Excel to work with the figures. Reports marked <b>{periodLabel}</b> use the period chosen at the top.</p>
      {groups.map((g) => (
        <section key={g.title} className="replib-group">
          <div className="replib-head"><h3>{g.title}</h3><span className="mini">{g.sub}</span></div>
          <div className="replib-grid">{g.reports.map((r) => <Card key={r.title} r={r} periodLabel={periodLabel} />)}</div>
        </section>
      ))}
      <section className="replib-group">
        <div className="replib-head"><h3>Sent every week</h3><span className="mini">Made automatically for everyone</span></div>
        <div className="panel replib-card"><div className="sc-head"><span className="sc-icon"><Icon name="clock" size={18} /></span>
          <div><h4>Weekly reports</h4><p className="mini">Each person&apos;s report for the week, made every Monday. Open past weeks or send this week&apos;s now.</p></div></div>
          <div className="row"><Link className="ghostlink" href="/reports/weekly">Open weekly reports</Link></div></div>
      </section>
    </div>
  );
}

export function Card({ r, periodLabel }: { r: Report; periodLabel: string }) {
  const toast = useToast();
  const [picked, setPicked] = useState("");
  const [busy, setBusy] = useState<Fmt | null>(null);
  const opts = r.choose?.options ?? [];
  const value = r.choose ? (opts.some((o) => o.value === picked) ? picked : opts[0]?.value ?? "") : "";
  const blocked = !!r.choose && !opts.length;
  const get = async (f: Fmt) => {
    setBusy(f);
    const name = opts.find((o) => o.value === value)?.label;
    await download(r.path(f, value), `${r.file}${name ? "-" + name.replace(/[^\w]+/g, "-") : ""}.${f}`).catch((e) => toast(e.message));
    setBusy(null);
  };
  return (
    <div className="panel replib-card">
      <div className="sc-head">
        <span className="sc-icon"><Icon name={r.icon} size={18} /></span>
        <div><h4>{r.title} {r.when !== "other" && <span className={`replib-when ${r.when === "today" ? "now" : ""}`}>{r.when === "today" ? "As of now" : periodLabel}</span>}</h4>
          <p className="mini">{r.text}</p></div>
      </div>
      {r.choose && (opts.length
        ? <label className="replib-pick">{r.choose.label}<select value={value} onChange={(e) => setPicked(e.target.value)}>{opts.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</select></label>
        : <p className="mini" style={{ margin: 0 }}>{r.choose.empty}</p>)}
      <div className="row">
        <button type="button" disabled={blocked || !!busy} onClick={() => get("pdf")}>{busy === "pdf" ? "Making…" : "PDF"}</button>
        <button type="button" className="ghost" disabled={blocked || !!busy} onClick={() => get("xlsx")}>{busy === "xlsx" ? "Making…" : "Excel"}</button>
      </div>
    </div>
  );
}

const iso = (d: Date) => d.toLocaleDateString("en-CA");
function ranges(): [string, string][] {
  const now = new Date(), y = now.getFullYear(), m = now.getMonth();
  return [["This month", `from=${iso(new Date(y, m, 1))}&to=${iso(now)}`], ["Last month", `from=${iso(new Date(y, m - 1, 1))}&to=${iso(new Date(y, m, 0))}`],
    ["This year", `from=${iso(new Date(y, 0, 1))}&to=${iso(now)}`], ["All time", "period=all"]];
}

/** The store keeper's and sales person's own reports: only their own work, as PDF or Excel. */
export function MyReports({ role }: { role: "store" | "sales" | "printer" }) {
  const all = ranges();
  const [pick, setPick] = useState(0);
  const [label, q] = all[pick];
  const pdf = (f: Fmt) => (f === "pdf" ? "&file=pdf" : "");
  const reports: Report[] = role === "printer" ? [
    { title: "My printing report", icon: "printer", when: "period", file: "printer-report",
      text: "Every job you printed: copier meter before and after, copies, extra pages, spoilt sheets, other copier work, paper used and meter gaps.",
      path: (f) => `printer-report/?${q}&file=${f}` },
    { title: "Waiting to print", icon: "inbox", when: "today", file: "waiting-to-print",
      text: "Print orders not yet printed, oldest first, with copies, pages, sides and about how much paper each needs.",
      path: (f) => `reports/waiting-print/${f === "pdf" ? "?file=pdf" : ""}` },
    { title: "What I printed", icon: "chart", when: "period", file: "my-summary",
      text: "Class by class: copies you printed and sheets spoilt, extra orders added together.",
      path: (f) => `period-summary/?${q}&file=${f}` },
  ] : role === "sales" ? [
    { title: "My sales report", icon: "route", when: "period", file: "sales-report",
      text: "What you received from the store, sold to each school, collected, handed in, and what schools still owe you.",
      path: (f) => `sales-report/?${q}&file=${f}` },
    { title: "My invoices", icon: "receipt", when: "period", file: "my-invoices",
      text: "Every invoice you gave schools, what each paid and still owes, and the total for each school.",
      path: (f) => `reports/invoices/?${q}${pdf(f)}` },
    { title: "Schools that owe me", icon: "alert", when: "today", file: "my-debts",
      text: "Each school you sold to that still owes, how old the debt is (0–30, 31–60, 61–90, over 90 days), overdue amounts and each unpaid invoice.",
      path: (f) => `reports/debts/${f === "pdf" ? "?file=pdf" : ""}` },
    { title: "My copies", icon: "box", when: "today", file: "my-copies",
      text: "Copies you received, handed back, sold and still hold, class by class, with their value, and what you sold to each school in the period.",
      path: (f) => `reports/my-copies/?${q}${pdf(f)}` },
    { title: "My schools", icon: "school", when: "period", file: "my-schools",
      text: "Every school you sold to, with contacts, what it bought in the period and all time, what it owes, and schools that stopped buying.",
      path: (f) => `reports/schools/?${q}${pdf(f)}` },
    { title: "Received and sold", icon: "chart", when: "period", file: "my-summary",
      text: "Class by class: what you received, handed back and sold, with the money.",
      path: (f) => `period-summary/?${q}&file=${f}` },
  ] : [
    { title: "My store report", icon: "box", when: "period", file: "store-report",
      text: "Copies you counted, gave out and took back, whether each sales person's count matched, and cash received and handed over.",
      path: (f) => `store-report/?${q}&file=${f}` },
    { title: "Stock in the store", icon: "grid", when: "today", file: "store-stock",
      text: "Copies in the store now, class by class, with what was given out and taken back, and copies still being counted by sales people.",
      path: (f) => `reports/stock/${f === "pdf" ? "?file=pdf" : ""}` },
    { title: "Copies given to sales people", icon: "route", when: "period", file: "given-out",
      text: "What each sales person got and handed back, class by class, and every hand-over with where it is now.",
      path: (f) => `reports/given-out/?${q}${pdf(f)}` },
    { title: "Counted, issued and returned", icon: "chart", when: "period", file: "my-summary",
      text: "Class by class: what you counted from the printers, gave to sales people and took back.",
      path: (f) => `period-summary/?${q}&file=${f}` },
  ];
  return (
    <section className="panel replib">
      <div className="replib-head"><h3>My reports</h3><span className="mini">PDF to print or share, Excel to work with the figures</span></div>
      <div className="seg" role="tablist" aria-label="Period">
        {all.map(([l], i) => <button key={l} type="button" className={pick === i ? "on" : ""} aria-selected={pick === i} onClick={() => setPick(i)}>{l}</button>)}
      </div>
      <div className="replib-grid">{reports.map((r) => <Card key={r.title} r={r} periodLabel={label} />)}</div>
    </section>
  );
}
