"use client";
import { useState } from "react";
import { Shell } from "@/components/Shell";
import { DataTable, Disclosure, EmptyCard, ErrorNote, PageHead, Pill, useAction, useToast } from "@/components/ui";
import { api, download } from "@/lib/api";
import { fmt, ugx, when } from "@/lib/format";
import { useData } from "@/lib/session";

const CLASSES: [string, string][] = [
  ["B", "Baby class"], ["M", "Middle class"], ["T", "Top class"], ["P1", "P.1"], ["P2", "P.2"],
  ["P3", "P.3"], ["P4", "P.4"], ["P5", "P.5"], ["P6", "P.6"], ["P7", "P.7"],
];
const LOWER = new Set(["B", "M", "T", "P1", "P2", "P3"]);
const KINDS: [string, string][] = [["BOT", "Beginning of Term (BOT)"], ["MOT", "Mid of Term (MOT)"], ["EOT", "End of Term (EOT)"]];

type Figures = { ordered: number; printed: number; pages_printed: number; sheets: number; spoilt: number; counted: number; issued: number;
  returned: number; sold: number; in_store: number; with_sales: number; value: number; collected: number; debt: number };
type ClassRow = Figures & { level: string; label: string; band: string; orders: number; price: number };
type Series = { id: number; kind: string; kind_label: string; term: number; year: number; title: string; lower_price: number; upper_price: number;
  exam_date: string | null; note: string; created_at: string; orders_count: number; totals: Figures; classes: ClassRow[] };
type Detail = Series & { orders: { order_no: number; created_at: string; by: string; totals: Figures;
  exams: (Figures & { id: number; level: string; label: string; pages: number; price: number; status: string })[] }[] };
type Line = { level: string; qty: number; pages: number };

export default function SeriesPage() {
  return <Shell allow={["owner"]}>{() => <TermExams />}</Shell>;
}

function TermExams() {
  const list = useData<Series[]>("series");
  const toast = useToast();
  const [year, setYear] = useState("");
  const rows = list.data ?? [];
  const years = [...new Set(rows.map((s) => s.year))].sort((a, b) => b - a);
  return (
    <>
      <ErrorNote error={list.error} />
      <PageHead title="Term exams" sub="Beginning, Mid and End of Term exams. One order prints every class, Baby class to P.7. Baby class to P.3 have one price, P.4 to P.7 another. Any extra copies during the term are an extra order. Each class then goes through printing, store and sales like any print order." />

      <Disclosure title="New term exam" sub="BOT, MOT or EOT: copies for each class" icon="plus" primary defaultOpen={!rows.length}>
        <NewSeries onDone={list.reload} />
      </Disclosure>

      {rows.length > 0 && (
        <section className="panel">
          <div className="row">
            <div className="grow"><b>Compare every term exam in Excel</b><br /><span className="mini">Copies printed, pages printed, sheets of paper, copies sold and money, each exam by class.</span></div>
            <select value={year} onChange={(e) => setYear(e.target.value)} style={{ width: "auto" }}>
              <option value="">All years</option>
              {years.map((y) => <option key={y} value={y}>{y}</option>)}
            </select>
            <button type="button" onClick={() => download(`series-excel/${year ? "?year=" + year : ""}`, "term-exams.xlsx").catch((e) => toast(e.message))}>Download Excel</button>
          </div>
        </section>
      )}

      {rows.length ? rows.map((s) => <SeriesCard key={s.id} s={s} onSaved={list.reload} />)
        : <EmptyCard icon="inbox">No term exams yet. Use “New term exam” above for your first BOT.</EmptyCard>}
    </>
  );
}

/** Copies and pages for each class. Quick fill puts the same number of copies in every class. */
function ClassGrid({ lines, setLines, prices }: { lines: Line[]; setLines: (l: Line[]) => void; prices?: [number, number] }) {
  const [fill, setFill] = useState("");
  const set = (i: number, k: "qty" | "pages", v: string) => setLines(lines.map((l, j) => (j === i ? { ...l, [k]: Number(v) || 0 } : l)));
  const total = lines.reduce((s, l) => s + l.qty, 0);
  const value = prices ? lines.reduce((s, l) => s + l.qty * (LOWER.has(l.level) ? prices[0] : prices[1]), 0) : 0;
  return (
    <div className="classgrid">
      <div className="row">
        <label className="grow" style={{ margin: 0 }}>Same copies for every class<input type="number" min={0} inputMode="numeric" value={fill} onChange={(e) => setFill(e.target.value)} placeholder="e.g. 1000" /></label>
        <button type="button" className="ghost" onClick={() => setLines(lines.map((l) => ({ ...l, qty: Number(fill) || 0 })))}>Fill all classes</button>
      </div>
      <table>
        <thead><tr><th>Class</th><th>Copies</th><th>Pages per copy</th></tr></thead>
        <tbody>
          {lines.map((l, i) => (
            <tr key={l.level} className={LOWER.has(l.level) ? "" : "upper"}>
              <td><b>{CLASSES.find((c) => c[0] === l.level)?.[1]}</b></td>
              <td><input aria-label="Copies" type="number" min={0} inputMode="numeric" value={l.qty || ""} placeholder="0" onChange={(e) => set(i, "qty", e.target.value)} /></td>
              <td><input aria-label="Pages per copy" type="number" min={1} inputMode="numeric" value={l.pages || ""} onChange={(e) => set(i, "pages", e.target.value)} /></td>
            </tr>
          ))}
        </tbody>
        <tfoot><tr><td>Total</td><td colSpan={2}><b>{fmt(total)}</b> copies{prices ? <> · worth {ugx(value)}</> : null} · {fmt(lines.reduce((s, l) => s + l.qty * l.pages, 0))} pages to print</td></tr></tfoot>
      </table>
    </div>
  );
}

const blankLines = (pages = 4): Line[] => CLASSES.map(([level]) => ({ level, qty: 0, pages }));

function NewSeries({ onDone }: { onDone: () => void }) {
  const { busy, run } = useAction();
  const [lines, setLines] = useState<Line[]>(blankLines());
  const [prices, setPrices] = useState<[number, number]>([0, 0]);
  return (
    <form onSubmit={async (e) => {
      e.preventDefault();
      const form = e.currentTarget, f = new FormData(form);
      const ok = await run(() => api("series", { body: {
        kind: f.get("kind"), term: Number(f.get("term")), year: Number(f.get("year")), lower_price: prices[0], upper_price: prices[1],
        exam_date: f.get("exam_date") || null, note: f.get("note"), sides: Number(f.get("sides")), numbered: f.get("numbered") === "1",
        lines: lines.filter((l) => l.qty > 0),
      } }), "Term exam ordered. The printers have been told.");
      if (ok) { form.reset(); setLines(blankLines()); setPrices([0, 0]); onDone(); }
    }}>
      <div className="grid3">
        <label>Exam<select name="kind" defaultValue="BOT">{KINDS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
        <label>Term<select name="term" defaultValue="1"><option value="1">Term 1</option><option value="2">Term 2</option><option value="3">Term 3</option></select></label>
        <label>Year<input name="year" type="number" min={2000} max={2100} inputMode="numeric" required defaultValue={new Date().getFullYear()} /></label>
        <label>Price per copy, Baby class to P.3 (UGX)<input type="number" min={0} inputMode="numeric" required value={prices[0] || ""} onChange={(e) => setPrices([Number(e.target.value), prices[1]])} placeholder="e.g. 1000" /></label>
        <label>Price per copy, P.4 to P.7 (UGX)<input type="number" min={0} inputMode="numeric" required value={prices[1] || ""} onChange={(e) => setPrices([prices[0], Number(e.target.value)])} placeholder="e.g. 1500" /></label>
        <label>Exam date (optional)<input name="exam_date" type="date" /></label>
        <label>Printed on<select name="sides" defaultValue="1"><option value="1">One side</option><option value="2">Both sides</option></select></label>
        <label>Serial numbers on copies<select name="numbered" defaultValue="1"><option value="1">Yes</option><option value="0">No</option></select></label>
        <label>Note for the printers (optional)<input name="note" maxLength={300} /></label>
      </div>
      <ClassGrid lines={lines} setLines={setLines} prices={prices} />
      <div><button disabled={busy}>Order the term exam</button></div>
    </form>
  );
}

function SeriesCard({ s, onSaved }: { s: Series; onSaved: () => void }) {
  const [open, setOpen] = useState<"" | "order" | "prices" | "orders">("");
  const toast = useToast();
  const t = s.totals;
  const toggle = (k: typeof open) => setOpen((o) => (o === k ? "" : k));
  return (
    <section className="ticket">
      <div className="head">
        <div className="t">
          <div className="no">{s.kind_label} · {s.orders_count} order{s.orders_count === 1 ? "" : "s"}</div>
          <h3>{s.title}</h3>
          <p className="sub">Baby class to P.3: {ugx(s.lower_price)} · P.4 to P.7: {ugx(s.upper_price)}{s.exam_date ? ` · exam ${when(s.exam_date)}` : ""}</p>
        </div>
        <Pill cls={t.printed >= t.ordered ? "p-ready" : t.printed ? "p-fold" : "p-done"}>{t.printed >= t.ordered ? "All printed" : t.printed ? "Printing" : "To print"}</Pill>
      </div>
      <p className="mini" style={{ margin: 0 }}>
        <b>{fmt(t.printed)}</b> of {fmt(t.ordered)} copies printed · {fmt(t.pages_printed)} pages · {fmt(t.sheets)} sheets of paper · {fmt(t.spoilt)} spoilt ·
        {" "}<b>{fmt(t.sold)}</b> sold · {ugx(t.collected)} collected · schools owe {ugx(t.debt)}
      </p>
      <DataTable<ClassRow> rows={s.classes} rowKey={(c) => c.level} empty="No classes ordered."
        columns={[
          { label: "Class", cell: (c) => <><b>{c.label}</b>{c.orders > 1 ? <span className="mini"> · {c.orders} orders</span> : null}</> },
          { label: "Ordered", cell: (c) => fmt(c.ordered) },
          { label: "Printed", cell: (c) => fmt(c.printed), bad: (c) => c.printed > 0 && c.printed < c.ordered },
          { label: "Pages printed", cell: (c) => fmt(c.pages_printed) },
          { label: "Sheets", cell: (c) => fmt(c.sheets) },
          { label: "In store", cell: (c) => fmt(c.in_store) },
          { label: "Sold", cell: (c) => fmt(c.sold) },
          { label: "Value", cell: (c) => fmt(c.value) },
        ]} />
      <div className="row">
        <button type="button" onClick={() => download(`series/${s.id}/excel`, `${s.title}.xlsx`).catch((e) => toast(e.message))}>Download Excel</button>
        <button type="button" className="ghost" onClick={() => toggle("order")}>{open === "order" ? "Close" : "Add an extra order"}</button>
        <button type="button" className="ghost" onClick={() => toggle("orders")}>{open === "orders" ? "Close" : "See each order"}</button>
        <button type="button" className="ghost" onClick={() => toggle("prices")}>{open === "prices" ? "Close" : "Change prices"}</button>
      </div>
      {open === "order" && <ExtraOrder s={s} onDone={() => { setOpen(""); onSaved(); }} />}
      {open === "prices" && <Prices s={s} onDone={() => { setOpen(""); onSaved(); }} />}
      {open === "orders" && <Orders id={s.id} />}
    </section>
  );
}

function ExtraOrder({ s, onDone }: { s: Series; onDone: () => void }) {
  const { busy, run } = useAction();
  // Start from the pages per copy each class had in this exam.
  const [lines, setLines] = useState<Line[]>(() => blankLines().map((l) => ({ ...l, pages: s.classes.find((c) => c.level === l.level) ? 0 : l.pages })));
  const detail = useData<Detail>(`series/${s.id}`);
  const pagesOf = (level: string) => detail.data?.orders.flatMap((o) => o.exams).find((e) => e.level === level)?.pages;
  const ready = lines.map((l) => ({ ...l, pages: l.pages || pagesOf(l.level) || 4 }));
  return (
    <form onSubmit={async (e) => {
      e.preventDefault();
      const f = new FormData(e.currentTarget);
      const ok = await run(() => api(`series/${s.id}/order`, { body: { lines: ready.filter((l) => l.qty > 0), note: f.get("note"),
        sides: Number(f.get("sides")), numbered: f.get("numbered") === "1" } }), "Extra order sent to the printers.");
      if (ok) onDone();
    }}>
      <p className="mini" style={{ margin: 0 }}>Only the classes that need more copies. Each becomes its own print order (order {s.orders_count + 1}) at this exam&apos;s prices.</p>
      <ClassGrid lines={ready} setLines={setLines} prices={[s.lower_price, s.upper_price]} />
      <div className="grid3">
        <label>Printed on<select name="sides" defaultValue="1"><option value="1">One side</option><option value="2">Both sides</option></select></label>
        <label>Serial numbers<select name="numbered" defaultValue="1"><option value="1">Yes</option><option value="0">No</option></select></label>
        <label>Note (e.g. who asked)<input name="note" maxLength={300} /></label>
      </div>
      <div><button disabled={busy}>Send extra order</button></div>
    </form>
  );
}

function Prices({ s, onDone }: { s: Series; onDone: () => void }) {
  const { busy, run } = useAction();
  return (
    <form onSubmit={async (e) => {
      e.preventDefault();
      const f = new FormData(e.currentTarget);
      if (await run(() => api(`series/${s.id}`, { method: "PATCH", body: { lower_price: Number(f.get("lower")), upper_price: Number(f.get("upper")) } }),
        "Prices changed for this exam's open orders")) onDone();
    }}>
      <div className="grid2">
        <label>Baby class to P.3 (UGX)<input name="lower" type="number" min={0} required defaultValue={s.lower_price} /></label>
        <label>P.4 to P.7 (UGX)<input name="upper" type="number" min={0} required defaultValue={s.upper_price} /></label>
      </div>
      <p className="mini" style={{ margin: 0 }}>Applies to sales from now on. Sales already recorded keep the price they were sold at.</p>
      <div><button disabled={busy}>Save prices</button></div>
    </form>
  );
}

function Orders({ id }: { id: number }) {
  const d = useData<Detail>(`series/${id}`);
  if (!d.data) return <p className="mini">Loading…</p>;
  return (
    <>
      {d.data.orders.map((o) => (
        <div key={o.order_no}>
          <h4 style={{ margin: "6px 0" }}>Order {o.order_no} <span className="mini">· {when(o.created_at)} by {o.by} · {fmt(o.totals.ordered)} copies, {fmt(o.totals.printed)} printed</span></h4>
          <DataTable rows={o.exams} rowKey={(e) => e.id} empty=""
            columns={[
              { label: "Class", cell: (e) => <b>{e.label}</b> },
              { label: "Pages", cell: (e) => e.pages },
              { label: "Ordered", cell: (e) => fmt(e.ordered) },
              { label: "Printed", cell: (e) => fmt(e.printed) },
              { label: "Pages printed", cell: (e) => fmt(e.pages_printed) },
              { label: "Status", cell: (e) => e.status },
            ]} />
        </div>
      ))}
    </>
  );
}
