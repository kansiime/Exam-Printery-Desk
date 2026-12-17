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
type Report = {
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

function Card({ r, periodLabel }: { r: Report; periodLabel: string }) {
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
