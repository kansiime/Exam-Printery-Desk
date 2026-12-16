"use client";
import Link from "next/link";
import { Suspense, useCallback, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { Shell } from "@/components/Shell";
import { DataTable, Disclosure, EmptyCard, ErrorNote, PageHead, Pill, useAction, useToast } from "@/components/ui";
import { api, download } from "@/lib/api";
import { fmt, ugx, when } from "@/lib/format";
import { type Me, useData } from "@/lib/session";
import { PrintingWork } from "@/components/PrintingWork";

const CLASSES: [string, string][] = [
  ["B", "Baby class"], ["M", "Middle class"], ["T", "Top class"], ["P1", "P.1"], ["P2", "P.2"],
  ["P3", "P.3"], ["P4", "P.4"], ["P5", "P.5"], ["P6", "P.6"], ["P7", "P.7"],
];
const LOWER = new Set(["B", "M", "T", "P1", "P2", "P3"]);
const KINDS: [string, string][] = [["BOT", "Beginning of Term (BOT)"], ["MOT", "Mid of Term (MOT)"], ["EOT", "End of Term (EOT)"],
  ["OTH", "Other exam (mock, test…)"]];

type Figures = { ordered: number; printed: number; pages_printed: number; sheets: number; spoilt: number; counted: number; issued: number;
  returned: number; sold: number; in_store: number; with_sales: number; value: number; collected: number; debt: number };
type ClassRow = Figures & { level: string; label: string; band: string; orders: number; price: number };
type Series = { id: number; kind: string; kind_label: string; term: number; year: number; title: string; lower_price: number; upper_price: number;
  exam_date: string | null; note: string; created_at: string; orders_count: number; totals: Figures; classes: ClassRow[];
  state: "open" | "closing" | "closed"; closed_at: string | null };
type Check = { state: "open" | "closing" | "closed"; title: string; ready: boolean; closing_started_at: string | null; closing_started_by: string;
  closed_at: string | null; closed_by: string; close_note: string;
  blockers: { what: string; who: string; detail: string; link: string }[];
  gaps: { what: string; copies: number; people: string[]; detail: string }[];
  copies: { ordered: number; printed: number; counted: number; lost_before_store: number; sold: number; with_sales: number;
    leftover_expected: number; leftover_counted: number; missing_in_store: number };
  money: { value: number; collected: number; debt: number };
  debts: { school: string; class: string; owes: number; due: string | null; sold_by: string }[] };
type Detail = Series & { orders: { order_no: number; created_at: string; by: string; totals: Figures;
  exams: (Figures & { id: number; level: string; label: string; pages: number; price: number; status: string })[] }[] };
type Line = { level: string; qty: number };

export default function SeriesPage() {
  return <Suspense fallback={null}><Shell allow={["owner"]}>{(me) => <PrintingPage me={me} />}</Shell></Suspense>;
}

type Tab = "print" | "order" | "exams";
const TAB_NAMES: Tab[] = ["print", "order", "exams"];

/** One place for printing: order a term exam, print each class (meter before and after), and follow every order. */
function PrintingPage({ me }: { me: Me }) {
  const params = useSearchParams();
  const router = useRouter();
  const asked = params.get("tab") as Tab | null;
  const [tab, setTabState] = useState<Tab>(asked && TAB_NAMES.includes(asked) ? asked : "print");
  const [waiting, setWaiting] = useState<number | null>(null);
  const list = useData<Series[]>("series");
  useEffect(() => { if (asked && TAB_NAMES.includes(asked)) setTabState(asked); }, [asked]);
  const [printKey, setPrintKey] = useState(0);
  const setTab = useCallback((t: Tab) => { setTabState(t); router.replace(`/owner/series?tab=${t}`, { scroll: false }); }, [router]);
  const onCount = useCallback((n: number) => setWaiting(n), []);
  const rows = list.data ?? [];
  return (
    <>
      <ErrorNote error={list.error} />
      <PageHead title="Printing" sub="Order an exam, print each class, then follow it to the store and the schools. Steps: 1. New order (copies for each class) → 2. To print (meter reading and photo before and after) → the store counts the copies." />
      <div className="seg print-tabs" role="tablist">
        <button type="button" role="tab" aria-selected={tab === "print"} className={tab === "print" ? "on" : ""} onClick={() => setTab("print")}>
          To print{waiting ? <span className="tabcount">{waiting}</span> : null}</button>
        <button type="button" role="tab" aria-selected={tab === "order"} className={tab === "order" ? "on" : ""} onClick={() => setTab("order")}>New order</button>
        <button type="button" role="tab" aria-selected={tab === "exams"} className={tab === "exams" ? "on" : ""} onClick={() => setTab("exams")}>
          Term exams{rows.length ? <span className="tabcount">{rows.length}</span> : null}</button>
      </div>
      <div className={`tabpanel ${tab === "print" ? "on" : ""}`}><PrintingWork key={printKey} me={me} onNew={() => setTab("order")} onCount={onCount} /></div>
      <div className={`tabpanel ${tab === "order" ? "on" : ""}`}>
        <section className="panel">
          <h3>New order</h3>
          <p className="mini" style={{ margin: 0 }}>BOT, MOT, EOT, or another exam such as a P.7 mock. Enter the copies for each class. Each class then appears under “To print”.</p>
          <NewSeries onDone={() => { list.reload(); setPrintKey((k) => k + 1); setTab("print"); }} />
        </section>
      </div>
      <div className={`tabpanel ${tab === "exams" ? "on" : ""}`}><TermExams list={list} onNew={() => setTab("order")} /></div>
    </>
  );
}

function TermExams({ list, onNew }: { list: ReturnType<typeof useData<Series[]>>; onNew: () => void }) {
  const toast = useToast();
  const [year, setYear] = useState("");
  const rows = list.data ?? [];
  const years = [...new Set(rows.map((s) => s.year))].sort((a, b) => b - a);
  return (
    <>
      <p className="mini" style={{ margin: 0 }}>Every order with each class&apos;s progress: printed, counted, issued, sold and money. Add an extra order for classes that need more copies, change prices, or close the term exam when it is finished.</p>

      {rows.length > 0 && (
        <section className="panel">
          <div className="row">
            <div className="grow"><b>Compare every term exam in Excel</b><br /><span className="mini">Copies printed, pages printed, sheets of paper, copies sold and money, each exam by class.</span></div>
            <select value={year} onChange={(e) => setYear(e.target.value)} style={{ width: "auto" }}>
              <option value="">All years</option>
              {years.map((y) => <option key={y} value={y}>{y}</option>)}
            </select>
            <button type="button" onClick={() => download(`series-excel/${year ? "?year=" + year : ""}`, "term-exams.xlsx").catch((e) => toast(e.message))}>Download Excel</button>
            <button type="button" className="ghost" onClick={() => download(`series-excel/?file=pdf${year ? "&year=" + year : ""}`, "term-exams.pdf").catch((e) => toast(e.message))}>Download PDF</button>
          </div>
        </section>
      )}

      {rows.length ? rows.map((s) => <SeriesCard key={s.id} s={s} onSaved={list.reload} />)
        : <EmptyCard icon="inbox">No term exams yet. <button type="button" className="ghost" onClick={onNew}>New order</button></EmptyCard>}
    </>
  );
}

/** Copies for each class, in two price bands. Quick fill puts the same number in every class of a band (or all). */
function ClassGrid({ lines, setLines, prices }: { lines: Line[]; setLines: (l: Line[]) => void; prices?: [number, number] }) {
  const [fill, setFill] = useState("");
  const set = (level: string, v: string) => setLines(lines.map((l) => (l.level === level ? { ...l, qty: Math.max(0, Number(v) || 0) } : l)));
  const fillBand = (lower: boolean | null) => setLines(lines.map((l) => (lower === null || LOWER.has(l.level) === lower ? { ...l, qty: Number(fill) || 0 } : l)));
  const total = lines.reduce((s, l) => s + l.qty, 0);
  const bands: { lower: boolean; title: string; price?: number }[] = [
    { lower: true, title: "Baby class to P.3", price: prices?.[0] }, { lower: false, title: "P.4 to P.7", price: prices?.[1] }];
  return (
    <div className="classpick">
      <div className="quickfill">
        <label>Same copies for many classes<input type="number" min={0} inputMode="numeric" value={fill} onChange={(e) => setFill(e.target.value)} placeholder="e.g. 1000" /></label>
        <div className="row">
          <button type="button" className="ghost" disabled={!fill} onClick={() => fillBand(null)}>Every class</button>
          <button type="button" className="ghost" disabled={!fill} onClick={() => fillBand(true)}>Baby–P.3</button>
          <button type="button" className="ghost" disabled={!fill} onClick={() => fillBand(false)}>P.4–P.7</button>
          {total > 0 && <button type="button" className="ghost" onClick={() => setLines(lines.map((l) => ({ ...l, qty: 0 })))}>Clear</button>}
        </div>
      </div>
      {bands.map((band) => {
        const mine = lines.filter((l) => LOWER.has(l.level) === band.lower);
        const copies = mine.reduce((s, l) => s + l.qty, 0);
        return (
          <div className={`band ${band.lower ? "lower" : "upper"}`} key={band.title}>
            <div className="band-head">
              <b>{band.title}</b>
              <span className="mini">{band.price != null ? `${ugx(band.price)} per copy` : "Price not set"} · {fmt(copies)} copies{band.price != null && copies ? ` · ${ugx(copies * band.price)}` : ""}</span>
            </div>
            <div className="tiles">
              {mine.map((l) => (
                <label key={l.level} className={`tile ${l.qty ? "on" : ""}`}>
                  <span>{CLASSES.find((c) => c[0] === l.level)?.[1]}</span>
                  <input aria-label={`Copies for ${CLASSES.find((c) => c[0] === l.level)?.[1]}`} type="number" min={0} inputMode="numeric"
                    value={l.qty || ""} placeholder="0" onChange={(e) => set(l.level, e.target.value)} />
                </label>
              ))}
            </div>
          </div>
        );
      })}
    </div>
  );
}

/** Sticky bar with the order's total and the button. */
function OrderBar({ lines, prices, busy, disabled, label }: { lines: Line[]; prices?: [number, number]; busy: boolean; disabled?: boolean; label: string }) {
  const total = lines.reduce((s, l) => s + l.qty, 0);
  const classes = lines.filter((l) => l.qty > 0).length;
  const value = prices ? lines.reduce((s, l) => s + l.qty * (LOWER.has(l.level) ? prices[0] : prices[1]), 0) : 0;
  return (
    <div className="orderbar">
      <div><b>{fmt(total)}</b> copies · {classes} class{classes === 1 ? "" : "es"}{prices && total ? <> · worth <b>{ugx(value)}</b></> : null}</div>
      <button disabled={busy || disabled || !total}>{label}</button>
    </div>
  );
}

const blankLines = (): Line[] => CLASSES.map(([level]) => ({ level, qty: 0 }));

function NewSeries({ onDone }: { onDone: () => void }) {
  const { busy, run } = useAction();
  const [lines, setLines] = useState<Line[]>(blankLines());
  const [kind, setKind] = useState("BOT");
  const [term, setTerm] = useState(1);
  const settings = useData<{ [k: string]: number | null }[]>("settings");
  const st = settings.data?.length === 1 ? settings.data[0] : null;
  const k = kind.toLowerCase();
  const lower = st?.[`${k}_lower`] ?? null, upper = st?.[`${k}_upper`] ?? null;
  const prices: [number, number] | undefined = lower != null && upper != null ? [lower, upper] : undefined;
  return (
    <form className="termform" onSubmit={async (e) => {
      e.preventDefault();
      const form = e.currentTarget, f = new FormData(form);
      const ok = await run(() => api("series", { body: {
        kind, name: f.get("name") || "", term, year: Number(f.get("year")),
        exam_date: f.get("exam_date") || null, note: f.get("note"), numbered: false,
        lines: lines.filter((l) => l.qty > 0),
      } }), "Term exam ordered.");
      if (ok) { form.reset(); setLines(blankLines()); setKind("BOT"); setTerm(1); onDone(); }
    }}>
      <div className="formstep">
        <span className="stepno">1</span>
        <div className="stepbody">
          <h4>Which exam?</h4>
          <div className="chips" role="radiogroup" aria-label="Exam">
            {KINDS.map(([v, l]) => <button type="button" role="radio" aria-checked={kind === v} key={v} className={`chip ${kind === v ? "on" : ""}`} onClick={() => setKind(v)}>{l}</button>)}
          </div>
          {kind === "OTH" && <label>Name of the exam<input name="name" required minLength={2} maxLength={80} placeholder="e.g. Mock 1, Weekly test 3" /></label>}
          <div className="termyear">
            <div className="chips" role="radiogroup" aria-label="Term">
              {[1, 2, 3].map((n) => <button type="button" role="radio" aria-checked={term === n} key={n} className={`chip ${term === n ? "on" : ""}`} onClick={() => setTerm(n)}>Term {n}</button>)}
            </div>
            <label className="year">Year<input name="year" type="number" min={2000} max={2100} inputMode="numeric" required defaultValue={new Date().getFullYear()} /></label>
          </div>
          {settings.data && (prices
            ? <p className="mini" style={{ margin: 0 }}>Prices from <Link href="/owner/settings">Settings</Link>: Baby class to P.3 {ugx(prices[0])}, P.4 to P.7 {ugx(prices[1])} per copy.</p>
            : st ? <div className="banner info">Set the {kind === "OTH" ? "other exam" : kind} prices per copy in <Link href="/owner/settings">Settings</Link> before ordering.</div>
            : <div className="banner info">Choose a branch at the top of the screen to order.</div>)}
        </div>
      </div>
      <div className="formstep">
        <span className="stepno">2</span>
        <div className="stepbody">
          <h4>Copies for each class</h4>
          <ClassGrid lines={lines} setLines={setLines} prices={prices} />
        </div>
      </div>
      <div className="formstep">
        <span className="stepno">3</span>
        <div className="stepbody">
          <h4>Details <span className="mini">(optional)</span></h4>
          <div className="grid2">
            <label>Exam date<input name="exam_date" type="date" /></label>
            <label>Note<input name="note" maxLength={300} placeholder="e.g. staple top left" /></label>
          </div>
        </div>
      </div>
      <OrderBar lines={lines} prices={prices} busy={busy} disabled={!prices} label="Order the term exam" />
    </form>
  );
}

function SeriesCard({ s, onSaved }: { s: Series; onSaved: () => void }) {
  const [open, setOpen] = useState<"" | "order" | "prices" | "orders" | "close">("");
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
        {s.state === "closed" ? <Pill cls="p-done">Closed</Pill> : s.state === "closing" ? <Pill cls="p-fold">Closing</Pill>
          : <Pill cls={t.printed >= t.ordered ? "p-ready" : t.printed ? "p-fold" : "p-done"}>{t.printed >= t.ordered ? "All printed" : t.printed ? "Printing" : "To print"}</Pill>}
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
        <button type="button" className="ghost" onClick={() => download(`series/${s.id}/excel/?file=pdf`, `${s.title}.pdf`).catch((e) => toast(e.message))}>Download PDF</button>
        {s.state !== "closed" && <button type="button" className="ghost" onClick={() => toggle("order")}>{open === "order" ? "Close" : "Add an extra order"}</button>}
        <button type="button" className="ghost" onClick={() => toggle("orders")}>{open === "orders" ? "Close" : "See each order"}</button>
        {s.state !== "closed" && <button type="button" className="ghost" onClick={() => toggle("prices")}>{open === "prices" ? "Close" : "Change prices"}</button>}
        <button type="button" className={s.state === "closing" ? "" : "ghost"} onClick={() => toggle("close")}>
          {open === "close" ? "Hide" : s.state === "closed" ? "Close-of-term report" : s.state === "closing" ? "Finish closing" : "Close this term exam"}</button>
      </div>
      {open === "close" && <CloseTerm id={s.id} onChanged={onSaved} />}
      {open === "order" && <ExtraOrder s={s} onDone={() => { setOpen(""); onSaved(); }} />}
      {open === "prices" && <Prices s={s} onDone={() => { setOpen(""); onSaved(); }} />}
      {open === "orders" && <Orders id={s.id} />}
    </section>
  );
}

function ExtraOrder({ s, onDone }: { s: Series; onDone: () => void }) {
  const { busy, run } = useAction();
  const [lines, setLines] = useState<Line[]>(blankLines);
  const ready = lines;
  return (
    <form onSubmit={async (e) => {
      e.preventDefault();
      const f = new FormData(e.currentTarget);
      const ok = await run(() => api(`series/${s.id}/order`, { body: { lines: ready.filter((l) => l.qty > 0), note: f.get("note"),
        numbered: false } }), "Extra order placed.");
      if (ok) onDone();
    }}>
      <p className="mini" style={{ margin: 0 }}>Only the classes that need more copies. Each becomes its own print order (order {s.orders_count + 1}) at this exam&apos;s prices.</p>
      <ClassGrid lines={ready} setLines={setLines} prices={[s.lower_price, s.upper_price]} />
      <div className="grid2">
        <label>Note (e.g. who asked)<input name="note" maxLength={300} /></label>
      </div>
      <OrderBar lines={ready} prices={[s.lower_price, s.upper_price]} busy={busy} label="Send extra order" />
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

/** Close of term: every copy and every shilling accounted for, each gap named against a person. */
function CloseTerm({ id, onChanged }: { id: number; onChanged: () => void }) {
  const d = useData<Check>(`series/${id}/close`);
  const { busy, run } = useAction();
  const [accept, setAccept] = useState(false);
  const c = d.data;
  if (!c) return <p className="mini">{d.error || "Checking…"}</p>;
  const act = async (body: Record<string, unknown>, ok: string) => {
    if (await run(() => api(`series/${id}/close`, { body }), ok)) { d.reload(); onChanged(); }
  };
  const k = c.copies;
  return (
    <div className="panel">
      {c.state === "open" && <>
        <h3>Close this term exam</h3>
        <p className="mini">When selling is done, start closing. Store keepers are asked to count the copies left of every class without seeing the records&apos;
          number, and sales people are told to return their copies and hand over all cash. It closes only when everything is accounted for.</p>
        <button disabled={busy} onClick={() => act({ action: "start" }, "Closing started. The store and sales people have been told.")}>Start closing</button>
      </>}
      {c.state === "closed" && <>
        <h3>Closed {when(c.closed_at)} by {c.closed_by}</h3>
        {c.close_note && <p className="mini" style={{ whiteSpace: "pre-line" }}>{c.close_note}</p>}
      </>}
      {c.state === "closing" && <h3>Closing since {when(c.closing_started_at)} {c.closing_started_by ? `(started by ${c.closing_started_by})` : ""}</h3>}

      {c.state !== "open" && <>
        <p className="mini" style={{ margin: 0 }}>
          Printed <b>{fmt(k.printed)}</b> · store counted <b>{fmt(k.counted)}</b>{k.lost_before_store ? <> · <b className="bad">{fmt(k.lost_before_store)}</b> lost before the store</> : null}
          {" "}· sold <b>{fmt(k.sold)}</b> · with sales people <b>{fmt(k.with_sales)}</b> · left in store: should be <b>{fmt(k.leftover_expected)}</b>, counted <b>{fmt(k.leftover_counted)}</b>
          {k.missing_in_store ? <> · <b className="bad">{fmt(k.missing_in_store)}</b> missing from the store</> : null}
          {" "}· value {ugx(c.money.value)} · collected {ugx(c.money.collected)} · schools owe {ugx(c.money.debt)}
        </p>
        {c.state === "closing" && (c.blockers.length ? <>
          <h4 style={{ margin: "10px 0 4px" }}>Still to do before it can close ({c.blockers.length})</h4>
          <DataTable rows={c.blockers} rowKey={(b) => b.what} empty=""
            columns={[{ label: "What", cell: (b) => <b>{b.what}</b> }, { label: "Who must act", cell: (b) => b.who }, { label: "What to do", cell: (b) => b.detail }]} />
        </> : <p><Pill cls="p-ready">Everything is done</Pill></p>)}
        {!!c.gaps.length && <>
          <h4 style={{ margin: "10px 0 4px" }}>Copies not accounted for{c.state === "closed" ? " (accepted)" : ""}</h4>
          <DataTable rows={c.gaps} rowKey={(g) => g.what} empty=""
            columns={[{ label: "Where", cell: (g) => <b>{g.what}</b> }, { label: "Copies", cell: (g) => fmt(g.copies) },
              { label: "People involved", cell: (g) => g.people.join(", ") }]} />
        </>}
        {!!c.debts.length && <Disclosure title={`Debts carried forward: ${c.debts.length} unpaid sale${c.debts.length > 1 ? "s" : ""}`} sub="Closing doesn't cancel debts. Schools can still pay." icon="receipt">
          <DataTable rows={c.debts} rowKey={(x) => `${x.school}-${x.class}-${x.owes}`} empty=""
            columns={[{ label: "School", cell: (x) => <b>{x.school}</b> }, { label: "Class", cell: (x) => x.class }, { label: "Owes", cell: (x) => ugx(x.owes) },
              { label: "Promised by", cell: (x) => (x.due ? when(x.due) : "") }, { label: "Sold by", cell: (x) => x.sold_by }]} />
        </Disclosure>}
      </>}

      {c.state === "closing" && c.ready && (
        <form onSubmit={(e) => {
          e.preventDefault();
          const note = String(new FormData(e.currentTarget).get("note") || "");
          act({ action: "close", note, accept_gaps: accept }, `${c.title} is closed`);
        }}>
          <label>{c.gaps.length ? "What happened to the missing copies? (required)" : "Note (optional)"}
            <textarea name="note" rows={2} minLength={c.gaps.length ? 10 : 0} required={!!c.gaps.length} /></label>
          {!!c.gaps.length && <label className="row" style={{ gap: 8 }}><input type="checkbox" checked={accept} onChange={(e) => setAccept(e.target.checked)} style={{ width: "auto" }} />
            I accept these gaps. They stay recorded against the people named.</label>}
          <div><button disabled={busy || (!!c.gaps.length && !accept)}>Close {c.title}</button></div>
          <p className="mini">Closing locks every class and order of this exam: no more printing, issuing or selling. Debts can still be paid.</p>
        </form>
      )}
      {c.state === "closing" && <div><button type="button" className="ghost" onClick={() => d.reload()}>Check again</button></div>}
      {c.state === "closed" && (
        <form onSubmit={(e) => {
          e.preventDefault();
          act({ action: "reopen", note: String(new FormData(e.currentTarget).get("note") || "") }, "Reopened");
        }}>
          <label>Reopen it (say why)<input name="note" minLength={10} required placeholder="e.g. a school returned unused copies" /></label>
          <div><button className="ghost" disabled={busy}>Reopen</button></div>
        </form>
      )}
    </div>
  );
}
