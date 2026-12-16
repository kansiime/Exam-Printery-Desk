"use client";
import { useState } from "react";
import { Shell } from "@/components/Shell";
import { EmptyCard, ErrorNote, PageHead } from "@/components/ui";
import { Icon } from "@/components/icons";
import { fmt, when } from "@/lib/format";
import { useData } from "@/lib/session";

type Fig = { ordered: number; printed: number; counted: number; issued: number; returned: number; sold: number; in_store: number; with_sales: number };
type Row = Fig & { level: string; label: string };
type Step = { at: string; who: string; what: string; qty: number; exam: string; classes: string; extra: string };
type Sheet = { choices: { series: { key: string; title: string }[]; exams: { key: string; title: string }[] }; key: string;
  title: string; subtitle: string; rows: Row[]; totals: Fig | null; steps: Step[] };

const COLS: [keyof Fig, string][] = [["ordered", "Ordered"], ["printed", "Printed"], ["counted", "Counted"], ["issued", "Issued"],
  ["returned", "Returned"], ["sold", "Sold"], ["in_store", "In store"], ["with_sales", "With sales"]];
const FLOW: [keyof Fig, string][] = [["ordered", "Ordered"], ["printed", "Printed"], ["counted", "Counted in store"], ["issued", "Issued to sales"],
  ["returned", "Returned"], ["sold", "Sold"]];

export default function SheetPage() {
  return <Shell allow={["owner"]}>{() => <WhatWasDone />}</Shell>;
}

function WhatWasDone() {
  const [pick, setPick] = useState("");
  const d = useData<Sheet>(`class-sheet${pick ? `?${pick}` : ""}`);
  const s = d.data;
  const t = s?.totals;
  return (
    <>
      <ErrorNote error={d.error} />
      <PageHead title="What was done" sub="One exam from order to sale, class by class: what was ordered, printed, counted in the store, issued, returned and sold, then every step with who did it and when. Print it or save it as PDF." />
      {s && !s.key && <EmptyCard icon="inbox">No exams ordered yet.</EmptyCard>}
      {s?.key && <>
        <div className="sheet-bar noprint">
          <label className="grow">Exam
            <select value={s.key} onChange={(e) => setPick(e.target.value)}>
              {!!s.choices.series.length && <optgroup label="Term exams">{s.choices.series.map((c) => <option key={c.key} value={c.key}>{c.title}</option>)}</optgroup>}
              {!!s.choices.exams.length && <optgroup label="Other exams">{s.choices.exams.map((c) => <option key={c.key} value={c.key}>{c.title}</option>)}</optgroup>}
            </select>
          </label>
          <button type="button" onClick={() => window.print()}><Icon name="printer" size={16} />Print or save PDF</button>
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
                  <tr key={r.level} className={r.level === "-" ? "unsplit" : ""}>
                    <th>{r.label}</th>{COLS.map(([k]) => <td key={k} className={gap(k, r) ? "gap" : ""}>{r[k] ? fmt(r[k]) : "–"}</td>)}
                  </tr>
                ))}
              </tbody>
              {t && <tfoot><tr><th>Total</th>{COLS.map(([k]) => <td key={k}>{fmt(t[k])}</td>)}</tr></tfoot>}
            </table></div>
          ) : <p className="mini">Nothing recorded yet.</p>}
          {s.rows.some((r) => r.level === "-") && <p className="mini">“Not split by class” holds numbers entered without the optional Baby to P.7 split.</p>}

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
