"use client";
import { useEffect, useState } from "react";
import { CancelOrReport, Disclosure, EmptyCard, ErrorNote, Feed, PhotoInput, T, useAction } from "@/components/ui";
import { api, toForm } from "@/lib/api";
import { fmt, when } from "@/lib/format";
import { Me, isBoss, useData } from "@/lib/session";
import { PrinterReportDownload } from "@/components/SalesReport";
import { ClassSplit, type Split, splitForm } from "@/components/ClassSplit";

type Exam = { id: number; name: string; level: string; classes: Split; ordered_qty: number; pages: number; sides: number; numbered: boolean; note: string; created_at: string; closed_at: string | null };
type Run = { id: number; exam: number; exam_name: string; machine: string; meter_before: number | null; meter_after: number | null; qty: number | null; started_at: string; done_at: string | null; by: string; created_by: number | null; photo_before: string | null; photo_after: string | null };
type Other = { id: number; description: string; machine: string; meter_before: number; meter_after: number; created_at: string };

/** The printing work: jobs waiting to print (meter before/after with photos), other copier work and what was printed lately.
 *  Shown on the Printing page (with ordering and term exams) and to printer accounts on /print. */
export function PrintingWork({ me, onNew, onCount }: { me: Me; onNew?: () => void; onCount?: (n: number) => void }) {
  const exams = useData<Exam[]>("exams");
  const runs = useData<Run[]>("prints");
  const others = useData<Other[]>("other-prints");
  const rules = useData<{ meter_required: boolean }>("print-rules");
  const need = !!rules.data?.meter_required;
  const reload = () => { exams.reload(); runs.reload(); others.reload(); };
  const done = new Set((runs.data ?? []).filter((r) => r.done_at).map((r) => r.exam));
  const todo = (exams.data ?? []).filter((e) => !done.has(e.id) && !e.closed_at);
  const recent: { key: string; at: string | null; text: React.ReactNode; act: React.ReactNode }[] = [
    ...(runs.data ?? []).filter((r) => r.done_at).map((r) => ({ key: "p" + r.id, at: r.done_at, text: <><b>{fmt(r.qty)}</b> copies · {r.exam_name} · {r.meter_before != null && r.meter_after != null ? <>meter {fmt(r.meter_before)} → {fmt(r.meter_after)} · </> : null}by {r.by}<span className="nphotos" style={{ marginTop: 6 }}>{[r.photo_before, r.photo_after].filter(Boolean).map((p) => <a key={p!} href={p!} target="_blank" rel="noopener"><img src={p!} alt="Meter photo" /></a>)}</span></>, act: <CancelOrReport type="print" id={r.id} onDone={reload} /> })),
    ...(others.data ?? []).map((o) => ({ key: "o" + o.id, at: o.created_at, text: <>Other printing: {o.description} · meter {fmt(o.meter_before)} → {fmt(o.meter_after)}</>, act: <CancelOrReport type="other" id={o.id} onDone={reload} /> })),
  ].sort((a, b) => String(b.at).localeCompare(String(a.at))).slice(0, 12);
  const waiting = exams.data ? todo.length : null;
  const groups: [string, Exam[]][] = [];
  for (const e of todo) {
    const key = orderOf(e.name);
    const g = groups.find(([t]) => t === key);
    if (g) g[1].push(e); else groups.push([key, [e]]);
  }
  useEffect(() => { if (waiting !== null) onCount?.(waiting); }, [waiting, onCount]);

  return (
    <>
      <ErrorNote error={exams.error || runs.error} />
      <p className="mini" style={{ margin: 0 }}>Tap <b>Start printing</b> for a class, then <b>Finished, post count</b> to send it to the store. {need ? "Enter the copier meter reading and take a photo of it before and after each job." : "The meter reading and photo are optional."}</p>
      {todo.length ? groups.map(([title, list]) => <JobGroup key={title} title={title} exams={list} runs={runs.data ?? []} me={me} need={need} onDone={reload} />)
        : <EmptyCard icon="printer">Nothing to print right now. {onNew ? <>Place an order and each class appears here to print. <button type="button" className="ghost" onClick={onNew}>New order</button></> : "New orders appear here."}</EmptyCard>}
      <OtherPrinting onDone={reload} />
      {me.role === "printer" && <section className="panel"><h3>My printing report</h3>
        <p className="mini" style={{ margin: 0 }}>A PDF of every job you printed: copier meter before and after, copies, extra pages, spoilt sheets, other copier work, paper used and any gaps in the meter.</p>
        <PrinterReportDownload />
      </section>}
      <section className="panel"><h3>Recently printed</h3><Feed items={recent} empty="Nothing printed yet." /></section>
    </>
  );
}

/** One order (a term exam or a single exam) with a compact row for each class still to print. */
function JobGroup({ title, exams, runs, me, need, onDone }: { title: string; exams: Exam[]; runs: Run[]; me: Me; need: boolean; onDone: () => void }) {
  const total = exams.reduce((n, e) => n + (e.ordered_qty || 0), 0);
  const going = exams.filter((e) => runs.some((r) => r.exam === e.id && !r.done_at)).length;
  return (
    <section className="jobgroup">
      <header>
        <div><h3>{title}</h3><div className="mini">{exams.length} {exams.length === 1 ? "class" : "classes"} to print · {fmt(total)} copies · ordered {when(exams[0].created_at)}{going ? ` · ${going} printing now` : ""}</div></div>
      </header>
      <div className="jobrows">
        {exams.map((e) => <JobRow key={e.id} exam={e} me={me} need={need} run={runs.find((r) => r.exam === e.id && !r.done_at)} onDone={onDone} />)}
      </div>
    </section>
  );
}

const classOf = (name: string) => { const i = name.lastIndexOf(" · "); return i >= 0 ? name.slice(i + 3) : name; };
const orderOf = (name: string) => { const i = name.lastIndexOf(" · "); return i >= 0 ? name.slice(0, i) : name; };

function JobRow({ exam, run, me, need, onDone }: { exam: Exam; run?: Run; me: Me; need: boolean; onDone: () => void }) {
  const [photo, setPhoto] = useState<Blob | null>(null);
  const [open, setMeter] = useState(false);
  const meter = open;
  const opt = need ? "" : " (optional)";
  const needPhoto = () => { if (need && !photo) throw new Error("Take a photo of the meter first."); };
  const [posting, setPosting] = useState(false);
  const [split, setSplit] = useState<Split>(exam.classes ?? {});
  const { busy, run: act } = useAction();
  const label = classOf(exam.name);
  const info = (
    <div className="jobinfo">
      <b>{label}</b>
      <span className="jobqty">{fmt(exam.ordered_qty)} <span className="mini">copies</span></span>
      {(run || exam.note) && <span className="mini">{run ? <>Printing since {when(run.started_at)}{run.by ? ` · ${run.by}` : ""}</> : null}{run && exam.note ? " · " : ""}{exam.note}</span>}
    </div>
  );

  if (!run) return (
    <form className="jobrow" onSubmit={async (e) => {
      e.preventDefault();
      const f = new FormData(e.currentTarget);
      const ok = await act(async () => { needPhoto(); return api("prints", { form: toForm({ exam: exam.id, meter_before: f.get("meter_before") || "", photo_before: photo }) }); }, `${label}: printing started. Post the count when it is finished.`);
      if (ok) { setPhoto(null); setMeter(false); onDone(); }
    }}>
      <div className="jobline">
        {info}
        <div className="jobacts">
          {!meter && !need && <button type="button" className="linkish" onClick={() => setMeter(true)}>+ Meter reading</button>}
          {need && !meter
            ? <button type="button" className="jobbtn" onClick={() => setMeter(true)}>Start printing</button>
            : <button className="jobbtn" disabled={busy}><T>{need ? "Start" : "Start printing"}</T></button>}
        </div>
      </div>
      {meter && <div className="jobmore">
        <label>Meter before{opt}<input name="meter_before" type="number" min={0} inputMode="numeric" required={need} placeholder="Read it off the copier" /></label>
        <PhotoInput id={`pb-${exam.id}`} label={`Photo of the meter${opt}`} value={photo} onChange={setPhoto} />
      </div>}
    </form>
  );

  if (run.created_by && run.created_by !== me.id && !isBoss(me)) return (
    <div className="jobrow"><div className="jobline">{info}<span className="mini">Only {run.by} can post the count.</span></div></div>
  );

  return (
    <form className="jobrow going" onSubmit={async (e) => {
      e.preventDefault();
      const f = new FormData(e.currentTarget);
      const ok = await act(async () => { needPhoto(); return api(`prints/${run.id}/finish`, { form: toForm({ qty: f.get("qty"), spoilt: f.get("spoilt") || 0, meter_after: f.get("meter_after") || "", photo_after: photo, classes: exam.level ? "" : splitForm(split) }) }); }, `${label}: sent to the store`);
      if (ok) { setPhoto(null); setPosting(false); onDone(); }
    }}>
      <div className="jobline">
        {info}
        <div className="jobacts">
          {!posting && <button type="button" className="jobbtn" onClick={() => setPosting(true)}>Finished, post count</button>}
        </div>
      </div>
      {posting && <div className="jobmore">
        <div className="grid2">
          <label>Good copies printed<input name="qty" type="number" min={0} inputMode="numeric" required defaultValue={exam.ordered_qty} /></label>
          <label>Spoilt sheets<input name="spoilt" type="number" min={0} inputMode="numeric" defaultValue={0} /></label>
        </div>
        {!exam.level && <ClassSplit value={split} onChange={setSplit} totalName="qty" />}
        {!meter && !need ? <div><button type="button" className="linkish" onClick={() => setMeter(true)}>+ Meter reading after (optional)</button></div> : <div className="grid2">
          <label>Meter after{opt}<input name="meter_after" type="number" min={0} inputMode="numeric" required={need} placeholder={run.meter_before != null ? `Before was ${fmt(run.meter_before)}` : "Read it off the copier"} /></label>
          <PhotoInput id={`pa-${exam.id}`} label={`Photo of the meter${opt}`} value={photo} onChange={setPhoto} />
        </div>}
        <div className="row" style={{ gap: 8 }}><button disabled={busy}><T>Send to store</T></button><button type="button" className="ghost" onClick={() => setPosting(false)}>Not yet</button></div>
      </div>}
    </form>
  );
}

function OtherPrinting({ onDone }: { onDone: () => void }) {
  const [before, setBefore] = useState<Blob | null>(null);
  const [after, setAfter] = useState<Blob | null>(null);
  const { busy, run } = useAction();
  return (
    <Disclosure title="Other printing (not exams)" sub="Record any other work on the copier, or the owner sees pages with no record" icon="printer">
      <form onSubmit={async (e) => {
        e.preventDefault();
        const form = e.currentTarget;
        const f = new FormData(form);
        const ok = await run(() => api("other-prints", { form: toForm({ description: f.get("description"), meter_before: f.get("meter_before"), meter_after: f.get("meter_after"), photo_before: before, photo_after: after }) }), "Other printing recorded");
        if (ok) { form.reset(); setBefore(null); setAfter(null); onDone(); }
      }}>
        <label>What was printed<input name="description" required placeholder="e.g. 50 receipts for a customer" /></label>
        <div className="grid2">
          <label>Meter before<input name="meter_before" type="number" min={0} inputMode="numeric" required /></label>
          <label>Meter after<input name="meter_after" type="number" min={0} inputMode="numeric" required /></label>
        </div>
        <div className="grid2">
          <PhotoInput id="ob" label="Photo of the meter before" value={before} onChange={setBefore} />
          <PhotoInput id="oa" label="Photo of the meter after" value={after} onChange={setAfter} />
        </div>
        <div><button disabled={busy}>Record other printing</button></div>
      </form>
    </Disclosure>
  );
}
