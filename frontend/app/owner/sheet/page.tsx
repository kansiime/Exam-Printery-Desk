"use client";
import { useState } from "react";
import { Shell } from "@/components/Shell";
import { EmptyCard, ErrorNote, PageHead, useToast } from "@/components/ui";
import { download } from "@/lib/api";
import { Icon } from "@/components/icons";
import { fmt, ugx, when } from "@/lib/format";
import { useData } from "@/lib/session";

type Fig = { ordered: number; printed: number; counted: number; issued: number; returned: number; sold: number; in_store: number; with_sales: number; value: number };
type Sale = { date: string; school: string; sales: string; exam: string; classes: string; copies: number; price: number; amount: number;
  paid_now: number; paid_later: number; owes: number; method: string; note_no: string; discount: string };
type Seller = { name: string; issued: number; returned: number; sold: number; holding: number; visits: number; amount: number; paid: number; owes: number; classes: string };
type SchoolSum = { name: string; visits: number; copies: number; amount: number; paid: number; owes: number; sellers: string; first: string; last: string; classes: string };
type ClassSale = { date: string; school: string; sales: string; exam: string; copies: number; price: number; amount: number };
type SaleTotal = { copies: number; amount: number; paid_now: number; paid_later: number; owes: number };
type Row = Fig & { level: string; label: string };
type Step = { at: string; who: string; what: string; qty: number; exam: string; classes: string; extra: string };
type Sheet = { choices: { series: { key: string; title: string }[]; exams: { key: string; title: string }[] }; key: string;
  title: string; subtitle: string; rows: Row[]; totals: Fig | null; steps: Step[]; sales: Sale[]; sales_total: SaleTotal; by_seller: Seller[]; by_school: SchoolSum[]; class_sales: Record<string, ClassSale[]> };

const COLS: [keyof Fig, string][] = [["ordered", "Ordered"], ["printed", "Printed"], ["counted", "Counted"], ["issued", "Issued"],
  ["returned", "Returned"], ["sold", "Sold"], ["in_store", "In store"], ["with_sales", "With sales"], ["value", "Sales value"]];
const FLOW: [keyof Fig, string][] = [["ordered", "Ordered"], ["printed", "Printed"], ["counted", "Counted in store"], ["issued", "Issued to sales"],
  ["returned", "Returned"], ["sold", "Sold"]];

export default function SheetPage() {
  return <Shell allow={["owner"]}>{() => <WhatWasDone />}</Shell>;
}

function WhatWasDone() {
  const [pick, setPick] = useState("");
  const [who, setWho] = useState("");
  const [school, setSchool] = useState("");
  const [cls, setCls] = useState("");
  const d = useData<Sheet>(`class-sheet${pick ? `?${pick}` : ""}`);
  const s = d.data;
  const t = s?.totals;
  const toast = useToast();
  const file = (pdf: boolean) => s && download(`class-sheet/excel/?${s.key}${pdf ? "&file=pdf" : ""}`, `what-was-done.${pdf ? "pdf" : "xlsx"}`).catch((e) => toast(e.message));
  const manyExams = !!s?.sales.some((x) => x.exam);
  const shown = (s?.sales ?? []).filter((x) => (!who || x.sales === who) && (!school || x.school === school));
  const tot = s ? shown.reduce((a, x) => ({ copies: a.copies + x.copies, amount: a.amount + x.amount, paid: a.paid + x.paid_now + x.paid_later, owes: a.owes + x.owes }),
    { copies: 0, amount: 0, paid: 0, owes: 0 }) : null;
  return (
    <>
      <ErrorNote error={d.error} />
      <PageHead title="What was done" sub="One exam from order to sale, class by class: what was ordered, printed, counted in the store, issued, returned and sold, every sale with its date, classes and amount, then every step with who did it and when. Download it as Excel or PDF, or print it." />
      {s && !s.key && <EmptyCard icon="inbox">No exams ordered yet.</EmptyCard>}
      {s?.key && <>
        <div className="sheet-bar noprint">
          <label className="grow">Exam
            <select value={s.key} onChange={(e) => { setPick(e.target.value); setWho(""); setSchool(""); setCls(""); }}>
              {!!s.choices.series.length && <optgroup label="Term exams">{s.choices.series.map((c) => <option key={c.key} value={c.key}>{c.title}</option>)}</optgroup>}
              {!!s.choices.exams.length && <optgroup label="Other exams">{s.choices.exams.map((c) => <option key={c.key} value={c.key}>{c.title}</option>)}</optgroup>}
            </select>
          </label>
          <div className="sheet-files">
            <button type="button" onClick={() => file(false)}>Download Excel</button>
            <button type="button" className="ghost" onClick={() => file(true)}>PDF</button>
            <button type="button" className="ghost" onClick={() => window.print()}><Icon name="printer" size={16} />Print</button>
          </div>
        </div>

        <article className="sheet">
          <header className="sheet-head">
            <div><h2>{s.title}</h2>{s.subtitle && <p className="mini">{s.subtitle}</p>}</div>
            <p className="mini">Made {when(new Date().toISOString())}</p>
          </header>

          {t && <div className="sheet-flow">
            {FLOW.map(([k, label], i) => (
              <div key={k} className={`sf ${gap(k, t) ? "gap" : ""}`}><span>{i + 1}. {label}</span><b>{fmt(t[k])}</b></div>
            ))}
          </div>}

          <h3>Class by class</h3>
          {s.rows.length ? (
            <div className="sheet-scroll"><table className="sheet-table">
              <thead><tr><th>Class</th>{COLS.map(([k, l]) => <th key={k}>{l}</th>)}</tr></thead>
              <tbody>
                {s.rows.map((r) => (
                  <tr key={r.level} className={`pick ${r.level === "-" ? "unsplit" : ""} ${cls === r.level ? "on" : ""}`} tabIndex={0} aria-pressed={cls === r.level}
                    onClick={() => setCls(cls === r.level ? "" : r.level)}
                    onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setCls(cls === r.level ? "" : r.level); } }}>
                    <th>{r.label}</th>{COLS.map(([k]) => <td key={k} className={gap(k, r) ? "gap" : ""}>{r[k] ? fmt(r[k]) : "–"}</td>)}
                  </tr>
                ))}
              </tbody>
              {t && <tfoot><tr><th>Total</th>{COLS.map(([k]) => <td key={k}>{fmt(t[k])}</td>)}</tr></tfoot>}
            </table></div>
          ) : <p className="mini">Nothing recorded yet.</p>}
          {s.rows.some((r) => r.level === "-") && <p className="mini">“Not split by class” holds numbers entered without the optional Baby to P.7 split.</p>}
          <p className="mini noprint">Tap a class to see who it was sold to. Each class has its own sheet in the Excel download.</p>
          {cls && (() => {
            const row = s.rows.find((r) => r.level === cls);
            const lines = s.class_sales[cls] ?? [];
            const many = lines.some((x) => x.exam);
            return (
              <div className="class-pane">
                <div className="class-pane-head"><h3>{row?.label}: what was sold</h3>
                  <button type="button" className="ghost chipx noprint" onClick={() => setCls("")}>Close</button></div>
                {lines.length ? (
                  <div className="sheet-scroll"><table className="sheet-table sales three">
                    <thead><tr><th>Date</th><th>School</th><th>Sold by</th>{many && <th>Exam</th>}<th>Copies</th><th>Price</th><th>Amount</th></tr></thead>
                    <tbody>{lines.map((x, i) => <tr key={i}><td>{when(x.date)}</td><th>{x.school}</th><td>{x.sales}</td>{many && <td>{x.exam}</td>}
                      <td>{fmt(x.copies)}</td><td>{fmt(x.price)}</td><td>{fmt(x.amount)}</td></tr>)}</tbody>
                    <tfoot><tr><th>Total</th><td colSpan={many ? 3 : 2}>{lines.length} sale{lines.length === 1 ? "" : "s"}</td>
                      <td>{fmt(lines.reduce((a, x) => a + x.copies, 0))}</td><td></td><td>{fmt(lines.reduce((a, x) => a + x.amount, 0))}</td></tr></tfoot>
                  </table></div>
                ) : <p className="mini">No copies of this class sold yet.</p>}
              </div>
            );
          })()}

          {!!s.by_seller.length && <>
            <h3>By sales person</h3>
            <div className="sellers">
              {s.by_seller.map((p) => (
                <button type="button" key={p.name} className={`seller ${who === p.name ? "on" : ""}`} aria-pressed={who === p.name}
                  onClick={() => setWho(who === p.name ? "" : p.name)}>
                  <span className="sl-head"><b>{p.name}</b><span className="mini">{p.visits} sale{p.visits === 1 ? "" : "s"}</span></span>
                  <span className="sl-money"><b>{ugx(p.amount)}</b><span className={p.owes > 0 ? "owes" : "mini"}>{p.owes > 0 ? `${ugx(p.owes)} owed` : "all paid"}</span></span>
                  <span className="sl-figs">
                    <span>Got <b>{fmt(p.issued)}</b></span><span>Sold <b>{fmt(p.sold)}</b></span>
                    <span>Returned <b>{fmt(p.returned)}</b></span><span>Holding <b>{fmt(p.holding)}</b></span>
                  </span>
                  {p.classes && <span className="mini">{p.classes}</span>}
                </button>
              ))}
            </div>
            <p className="mini noprint">Tap a person to see only their sales below. Each person has their own sheet in the Excel download.</p>
          </>}

          {!!s.by_school.length && <>
            <h3>By school</h3>
            <div className="sheet-scroll"><table className="sheet-table sales schools">
              <thead><tr><th>School</th><th>Sales</th><th>Classes</th><th>Last sale</th><th>Copies</th><th>Amount</th><th>Paid</th><th>Still owed</th></tr></thead>
              <tbody>
                {s.by_school.map((x) => (
                  <tr key={x.name} className={`pick ${school === x.name ? "on" : ""}`} tabIndex={0} aria-pressed={school === x.name}
                    onClick={() => setSchool(school === x.name ? "" : x.name)}
                    onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setSchool(school === x.name ? "" : x.name); } }}>
                    <th>{x.name}<span className="mini sold-by">by {x.sellers}</span></th><td>{x.visits}</td><td className="cls">{x.classes || "–"}</td>
                    <td>{when(x.last)}</td><td>{fmt(x.copies)}</td><td>{fmt(x.amount)}</td><td>{fmt(x.paid)}</td>
                    <td className={x.owes > 0 ? "gap" : ""}>{x.owes > 0 ? fmt(x.owes) : "–"}</td>
                  </tr>
                ))}
              </tbody>
            </table></div>
            <p className="mini noprint">Tap a school to see only its sales below. Each school has its own sheet in the Excel download.</p>
          </>}

          <h3>What was sold{school && <> to {school}</>}{who && <> by {who}</>}
            {(who || school) && <button type="button" className="ghost chipx noprint" onClick={() => { setWho(""); setSchool(""); }}>Show all sales</button>}</h3>
          {shown.length ? (
            <div className="sheet-scroll"><table className="sheet-table sales">
              <thead><tr><th>Date</th><th>School</th><th>Sold by</th>{manyExams && <th>Exam</th>}<th>Classes</th><th>Copies</th><th>Amount</th><th>Paid</th><th>Still owed</th></tr></thead>
              <tbody>
                {shown.map((x, i) => (
                  <tr key={i}>
                    <td>{when(x.date)}</td><th>{x.school}</th><td>{x.sales}</td>{manyExams && <td>{x.exam}</td>}
                    <td className="cls">{x.classes}</td><td>{fmt(x.copies)}</td>
                    <td title={`${fmt(x.copies)} × ${fmt(x.price)}`}>{fmt(x.amount)}</td>
                    <td title={x.paid_later ? `${fmt(x.paid_now)} at the visit, ${fmt(x.paid_later)} later · ${x.method}` : x.method}>{fmt(x.paid_now + x.paid_later)}</td>
                    <td className={x.owes > 0 ? "gap" : ""}>{x.owes > 0 ? fmt(x.owes) : "–"}</td>
                  </tr>
                ))}
              </tbody>
              {tot && <tfoot><tr><th>Total</th><td colSpan={manyExams ? 4 : 3}>{shown.length} sale{shown.length === 1 ? "" : "s"}</td><td>{fmt(tot.copies)}</td>
                <td>{fmt(tot.amount)}</td><td>{fmt(tot.paid)}</td><td>{fmt(tot.owes)}</td></tr></tfoot>}
            </table></div>
          ) : <p className="mini">Nothing sold yet.</p>}
          {!!shown.length && tot && <p className="mini">Sales worth {ugx(tot.amount)}, {ugx(tot.paid)} paid, {ugx(tot.owes)} still owed. Amounts in UGX.</p>}

          <h3>Step by step</h3>
          {s.steps.length ? (
            <ol className="sheet-steps">
              {s.steps.map((x, i) => (
                <li key={i}>
                  <time>{when(x.at)}</time>
                  <div><b>{x.what}</b> · {fmt(x.qty)} copies{x.exam && <> · {x.exam}</>}
                    <span className="mini">{[x.who && `by ${x.who}`, x.classes, x.extra].filter(Boolean).join(" · ")}</span></div>
                </li>
              ))}
            </ol>
          ) : <p className="mini">No steps yet.</p>}
        </article>
      </>}
    </>
  );
}

/** Numbers that should match but don't: printed vs ordered, store count vs printed. */
function gap(k: keyof Fig, r: Fig) {
  if (k === "printed") return r.printed > 0 && r.printed < r.ordered;
  if (k === "counted") return r.counted > 0 && r.counted !== r.printed;
  return false;
}
