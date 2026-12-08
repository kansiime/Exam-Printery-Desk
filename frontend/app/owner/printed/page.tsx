"use client";
import { useState } from "react";
import { Shell } from "@/components/Shell";
import { DataTable, Disclosure, ErrorNote, PageHead, useAction, useToast } from "@/components/ui";
import { api, download } from "@/lib/api";
import { fmt, when } from "@/lib/format";
import { useData } from "@/lib/session";

type Fig = { jobs: number; copies: number; pages: number; sheets: number; spoilt: number };
type Report = {
  year: number; term: number; title: string; starts: string; ends: string; dates_set: boolean;
  totals: { term_exams: Fig; other_orders: Fig; other_jobs: Fig; all: Fig };
  by_class: { level: string; label: string; ordered: number; BOT: number; MOT: number; EOT: number; OTH: number; copies: number; pages: number; sheets: number }[];
  by_exam: (Fig & { id: number; title: string; kind: string; orders: number; ordered: number })[];
  other_orders: (Fig & { exam: number; name: string; ordered: number; pages_per_copy: number; last: string })[];
  other_jobs: { date: string; what: string; machine: string; by: string; pages: number }[];
  by_printer: (Fig & { name: string })[]; by_machine: (Fig & { name: string })[]; by_week: (Fig & { week: string })[];
  paper: { given: number; used: number; difference: number };
  terms: { year: number; term: number; title: string }[];
};

export default function PrintedPage() {
  return <Shell allow={["owner"]}>{() => <Printed />}</Shell>;
}

function Printed() {
  const [pick, setPick] = useState("");
  const r = useData<Report>(`printed${pick ? `?${pick}` : ""}`);
  const toast = useToast();
  const d = r.data;
  const q = d ? `year=${d.year}&term=${d.term}` : "";
  const t = d?.totals;
  const kinds = d ? (["BOT", "MOT", "EOT", "OTH"] as const).filter((k) => d.by_class.some((c) => c[k] > 0)) : [];
  return (
    <>
      <ErrorNote error={r.error} />
      <PageHead title="Printed per term" sub="Everything printed in a school term: BOT, MOT and EOT together and class by class, other print orders and other copier jobs, by printer, copier and week." />
      {d && <>
        <section className="panel">
          <div className="row">
            <div className="grow"><b>{d.title}</b><br />
              <span className="mini">{when(d.starts)} to {when(d.ends)}{d.dates_set ? "" : " (usual dates; set the real ones below)"}</span></div>
            <select value={q} onChange={(e) => setPick(e.target.value)} style={{ width: "auto" }}>
              {d.terms.some((x) => x.year === d.year && x.term === d.term) ? null : <option value={q}>{d.title}</option>}
              {d.terms.map((x) => <option key={x.title} value={`year=${x.year}&term=${x.term}`}>{x.title}</option>)}
            </select>
            <button type="button" onClick={() => download(`printed/excel/?${q}`, `printed-term-${d.term}-${d.year}.xlsx`).catch((e) => toast(e.message))}>Download Excel</button>
            <button type="button" className="ghost" onClick={() => download(`printed/excel/?${q}&file=pdf`, `printed-term-${d.term}-${d.year}.pdf`).catch((e) => toast(e.message))}>Download PDF</button>
          </div>
        </section>

        <div className="kpis">
          <div className="kpi"><div className="l">Copies printed</div><div className="v">{fmt(t!.all.copies)}</div></div>
          <div className="kpi"><div className="l">Term exam copies</div><div className="v">{fmt(t!.term_exams.copies)}</div></div>
          <div className="kpi"><div className="l">Pages printed</div><div className="v">{fmt(t!.all.pages)}</div></div>
          <div className="kpi"><div className="l">Sheets of paper</div><div className="v">{fmt(t!.all.sheets)}</div></div>
        </div>

        <section className="block">
          <h3>What was printed</h3>
          <DataTable rows={[["Term exams (BOT, MOT, EOT)", t!.term_exams], ["Other print orders", t!.other_orders], ["Other copier jobs", t!.other_jobs], ["Total", t!.all]] as [string, Fig][]}
            rowKey={(x) => x[0]} empty=""
            columns={[{ label: "Printing", cell: (x) => <b>{x[0]}</b> }, { label: "Jobs", cell: (x) => fmt(x[1].jobs) }, { label: "Copies", cell: (x) => fmt(x[1].copies) },
              { label: "Pages", cell: (x) => fmt(x[1].pages) }, { label: "Sheets", cell: (x) => fmt(x[1].sheets) }, { label: "Spoilt", cell: (x) => fmt(x[1].spoilt) }]} />
        </section>

        <section className="block">
          <h3>Term exams, class by class</h3>
          <DataTable rows={d.by_class} rowKey={(c) => c.level || "other"} empty="No term exams printed in this term yet."
            columns={[{ label: "Class", cell: (c) => <b>{c.label}</b> }, { label: "Ordered", cell: (c) => fmt(c.ordered) },
              ...kinds.map((k) => ({ label: `${k === "OTH" ? "Other exams" : k} printed`, cell: (c: Report["by_class"][number]) => fmt(c[k]) })),
              { label: "Total printed", cell: (c) => <b>{fmt(c.copies)}</b> }, { label: "Pages", cell: (c) => fmt(c.pages) }, { label: "Sheets", cell: (c) => fmt(c.sheets) }]} />
        </section>

        <section className="block">
          <h3>Each term exam</h3>
          <DataTable rows={d.by_exam} rowKey={(x) => x.id} empty="No term exams in this term."
            columns={[{ label: "Exam", cell: (x) => <b>{x.title}</b> }, { label: "Orders", cell: (x) => x.orders }, { label: "Ordered", cell: (x) => fmt(x.ordered) },
              { label: "Printed", cell: (x) => fmt(x.copies) }, { label: "Pages", cell: (x) => fmt(x.pages) }, { label: "Sheets", cell: (x) => fmt(x.sheets) }]} />
        </section>

        <div className="split">
          <section className="panel"><h3>Other print orders</h3>
            <DataTable rows={d.other_orders} rowKey={(x) => x.exam} empty="None printed in this term."
              columns={[{ label: "Order", cell: (x) => <b>{x.name}</b> }, { label: "Printed", cell: (x) => fmt(x.copies) }, { label: "Pages", cell: (x) => fmt(x.pages) },
                { label: "Last printed", cell: (x) => when(x.last) }]} />
          </section>
          <section className="panel"><h3>Other copier jobs</h3>
            <DataTable rows={d.other_jobs} rowKey={(x) => `${x.date}-${x.what}`} empty="None in this term."
              columns={[{ label: "Job", cell: (x) => <b>{x.what}</b> }, { label: "Pages", cell: (x) => fmt(x.pages) }, { label: "By", cell: (x) => x.by }, { label: "Date", cell: (x) => when(x.date) }]} />
          </section>
        </div>

        <div className="split">
          <section className="panel"><h3>By printer</h3>
            <DataTable rows={d.by_printer} rowKey={(x) => x.name} empty="No printing yet."
              columns={[{ label: "Printer", cell: (x) => <b>{x.name}</b> }, { label: "Jobs", cell: (x) => fmt(x.jobs) }, { label: "Copies", cell: (x) => fmt(x.copies) },
                { label: "Pages", cell: (x) => fmt(x.pages) }, { label: "Spoilt", cell: (x) => fmt(x.spoilt) }]} />
          </section>
          <section className="panel"><h3>By copier</h3>
            <DataTable rows={d.by_machine} rowKey={(x) => x.name} empty="No printing yet."
              columns={[{ label: "Copier", cell: (x) => <b>{x.name}</b> }, { label: "Jobs", cell: (x) => fmt(x.jobs) }, { label: "Pages", cell: (x) => fmt(x.pages) }]} />
          </section>
        </div>

        <section className="block">
          <h3>Week by week</h3>
          <DataTable rows={d.by_week} rowKey={(x) => x.week} empty="No printing yet."
            columns={[{ label: "Week starting", cell: (x) => <b>{when(x.week)}</b> }, { label: "Jobs", cell: (x) => fmt(x.jobs) }, { label: "Copies", cell: (x) => fmt(x.copies) },
              { label: "Pages", cell: (x) => fmt(x.pages) }, { label: "Sheets", cell: (x) => fmt(x.sheets) }]} />
          <p className="mini">Paper given to the printers this term: <b>{fmt(d.paper.given)}</b> sheets · used by the copier meter: <b>{fmt(d.paper.used)}</b>
            {" "}· difference: <b>{fmt(d.paper.difference)}</b></p>
        </section>

        <Disclosure title="Term dates" sub="So other printing is counted in the right term" icon="clock">
          <TermDates year={d.year} onDone={r.reload} />
        </Disclosure>
      </>}
      {!d && !r.error && <p className="mini">Loading…</p>}
    </>
  );
}

function TermDates({ year, onDone }: { year: number; onDone: () => void }) {
  const [y, setY] = useState(year);
  const terms = useData<{ year: number; term: number; starts: string; ends: string; set: boolean }[]>(`term-dates?year=${y}`);
  const { busy, run } = useAction();
  return (
    <>
      <label style={{ maxWidth: 160 }}>Year<input type="number" value={y} onChange={(e) => setY(Number(e.target.value) || year)} /></label>
      {(terms.data ?? []).map((t) => (
        <form key={`${t.year}-${t.term}`} className="row" onSubmit={async (e) => {
          e.preventDefault();
          const f = new FormData(e.currentTarget);
          if (await run(() => api("term-dates", { body: { year: t.year, term: t.term, starts: f.get("starts"), ends: f.get("ends") } }), `Term ${t.term} ${t.year} dates saved`)) {
            terms.reload(); onDone();
          }
        }}>
          <b style={{ minWidth: 70 }}>Term {t.term}</b>
          <label className="grow" style={{ margin: 0 }}>First day<input name="starts" type="date" required defaultValue={t.starts} /></label>
          <label className="grow" style={{ margin: 0 }}>Last day<input name="ends" type="date" required defaultValue={t.ends} /></label>
          <button className="ghost" disabled={busy}>{t.set ? "Save" : "Set dates"}</button>
        </form>
      ))}
      <p className="mini">Term exams always count in their own term. Other print orders and copier jobs count in the term whose dates they were printed in.</p>
    </>
  );
}
