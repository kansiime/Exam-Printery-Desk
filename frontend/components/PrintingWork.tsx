"use client";
import { useEffect, useState } from "react";
import { CancelOrReport, Disclosure, EmptyCard, ErrorNote, PhotoInput, Pill, T, useAction } from "@/components/ui";
import { api, toForm } from "@/lib/api";
import { fmt, when } from "@/lib/format";
import { Me, isBoss, useData } from "@/lib/session";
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
  const recent: { key: string; at: string | null; name: string; qty: number | null; meter: string; by: string; photos: string[]; act: React.ReactNode }[] = [
    ...(runs.data ?? []).filter((r) => r.done_at).map((r) => ({ key: "p" + r.id, at: r.done_at, name: r.exam_name, qty: r.qty,
      meter: r.meter_before != null && r.meter_after != null ? `${fmt(r.meter_before)} → ${fmt(r.meter_after)}` : "—", by: r.by,
      photos: [r.photo_before, r.photo_after].filter(Boolean) as string[], act: <CancelOrReport type="print" id={r.id} onDone={reload} /> })),
    ...(others.data ?? []).map((o) => ({ key: "o" + o.id, at: o.created_at, name: `Other printing · ${o.description}`, qty: null,
      meter: `${fmt(o.meter_before)} → ${fmt(o.meter_after)}`, by: "", photos: [], act: <CancelOrReport type="other" id={o.id} onDone={reload} /> })),
  ].sort((a, b) => String(b.at).localeCompare(String(a.at))).slice(0, 20);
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
      <p className="mini" style={{ margin: 0 }}>Tap <b>Start</b> for a class. When it is printed, type the good copies and tap <b>Send to store</b>. {need ? "Enter the copier meter reading and take a photo of it before and after each job." : "The meter reading and photo are optional."}</p>
      {todo.length ? <PrintTable groups={groups} runs={runs.data ?? []} me={me} need={need} onDone={reload} />
        : <EmptyCard icon="printer">Nothing to print right now. {onNew ? <>Place an order and each class appears here to print. <button type="button" className="ghost" onClick={onNew}>New order</button></> : "New orders appear here."}</EmptyCard>}
      <OtherPrinting onDone={reload} />
      <section className="panel stockmoves"><h3>Recently printed</h3>
        {!recent.length ? <p className="mini" style={{ margin: 0 }}>Nothing printed yet.</p> : (
          <div className="tablewrap"><table className="movetable issuedtable">
            <thead><tr><th className="hide-sm">Date</th><th>Class</th><th className="n">Copies</th><th className="hide-sm">Meter</th><th className="hide-sm">By</th><th className="hide-sm">Photos</th><th className="hide-sm" /></tr></thead>
            <tbody>{recent.map((r) => (
              <tr key={r.key}>
                <td className="hide-sm mini">{r.at ? when(r.at) : ""}</td>
                <td><b>{classOf(r.name)}</b><span className="mini sub">{orderOf(r.name)}</span><span className="mini show-sm-block">{r.at ? when(r.at) : ""}{r.by ? ` · ${r.by}` : ""}</span></td>
                <td className="n"><b>{r.qty == null ? "—" : fmt(r.qty)}</b></td>
                <td className="hide-sm mini">{r.meter}</td>
                <td className="hide-sm">{r.by || "—"}</td>
                <td className="hide-sm"><span className="nphotos">{r.photos.map((p) => <a key={p} href={p} target="_blank" rel="noopener"><img src={p} alt="Meter photo" /></a>)}</span></td>
                <td className="hide-sm">{r.act}</td>
              </tr>
            ))}</tbody>
            <tfoot><tr><td className="hide-sm">Total</td><td><span className="show-sm">Total</span></td><td className="n">{fmt(recent.reduce((t, r) => t + (r.qty ?? 0), 0))}</td><td className="hide-sm" colSpan={4} /></tr></tfoot>
          </table></div>
        )}
      </section>
    </>
  );
}

const classOf = (name: string) => { const i = name.lastIndexOf(" · "); return i >= 0 ? name.slice(i + 3) : name; };
const orderOf = (name: string) => { const i = name.lastIndexOf(" · "); return i >= 0 ? name.slice(0, i) : name; };

type Entry = { meter?: string; photo?: Blob | null; qty?: string; spoilt?: string; open?: boolean; split?: Split };

/** Every class still to print, as one table like the store's: start a class, then type the good copies and send it to the store.
 *  Several finished classes can be sent together. */
function PrintTable({ groups, runs, me, need, onDone }: { groups: [string, Exam[]][]; runs: Run[]; me: Me; need: boolean; onDone: () => void }) {
  const { busy, run: act } = useAction();
  const [rows, setRows] = useState<Record<number, Entry>>({});
  const set = (id: number, v: Entry) => setRows((r) => ({ ...r, [id]: { ...r[id], ...v } }));
  const opt = need ? "" : " (optional)";
  const runOf = (e: Exam) => runs.find((r) => r.exam === e.id && !r.done_at);
  const mine = (r?: Run) => !!r && (!r.created_by || r.created_by === me.id || isBoss(me));
  const all = groups.flatMap(([, list]) => list);
  const ready = all.filter((e) => { const r = runOf(e); const x = rows[e.id] ?? {}; return mine(r) && (!need || (x.meter && x.photo)); });
  const ordered = all.reduce((t, e) => t + (e.ordered_qty || 0), 0);
  const good = (e: Exam) => Number(rows[e.id]?.qty ?? e.ordered_qty);

  const start = (e: Exam) => act(async () => {
    const x = rows[e.id] ?? {};
    if (need && (!x.meter || !x.photo)) { set(e.id, { open: true }); throw new Error(`${classOf(e.name)}: enter the meter reading and take its photo first.`); }
    await api("prints", { form: toForm({ exam: e.id, meter_before: x.meter || "", photo_before: x.photo ?? null }) });
    set(e.id, { meter: "", photo: null, open: false });
  }, `${classOf(e.name)}: printing started. Type the good copies when it is finished.`).then((ok) => ok && onDone());

  const finish = (list: Exam[]) => act(async () => {
    for (const e of list) {
      const r = runOf(e)!; const x = rows[e.id] ?? {};
      if (need && (!x.meter || !x.photo)) throw new Error(`${classOf(e.name)}: enter the meter reading after, and take its photo.`);
      await api(`prints/${r.id}/finish`, { form: toForm({ qty: x.qty ?? e.ordered_qty, spoilt: x.spoilt || 0, meter_after: x.meter || "", photo_after: x.photo ?? null,
        classes: e.level ? "" : splitForm(x.split ?? e.classes ?? {}) }) });
      set(e.id, { meter: "", photo: null, qty: undefined, spoilt: undefined, open: false });
    }
  }, list.length > 1 ? `${list.length} classes sent to the store` : `${classOf(list[0].name)}: sent to the store`).then((ok) => ok && onDone());

  return (
    <section className="panel stockmoves">
      <div className="tablewrap"><table className="movetable printtable">
        <thead><tr>
          <th>Class</th><th className="n">Ordered</th><th className="hide-sm">Status</th>
          <th className="n"><span className="hide-sm">Good copies</span><span className="show-sm">Good</span></th><th className="n hide-sm">Spoilt</th><th className="hide-sm" />
        </tr></thead>
        <tbody>
          {groups.map(([title, list]) => [
            <tr key={"g" + title} className="grp"><td colSpan={6}>{title} <span className="mini">· {list.length} class{list.length > 1 ? "es" : ""} · {fmt(list.reduce((t, e) => t + (e.ordered_qty || 0), 0))} copies · ordered {when(list[0].created_at)}</span></td></tr>,
            ...list.flatMap((e) => {
              const r = runOf(e), x = rows[e.id] ?? {}, label = classOf(e.name);
              const going = !!r, can = going ? mine(r) : true;
              const actions = !can ? <span className="mini">Only {r!.by} can post</span> : <>
                {!need && !x.open && <button type="button" className="linkish" onClick={() => set(e.id, { open: true })}>+ Meter</button>}
                {going
                  ? <button type="button" className="jobbtn" disabled={busy} onClick={() => finish([e])}><T>Send to store</T></button>
                  : <button type="button" className="jobbtn" disabled={busy} onClick={() => start(e)}><T>Start</T></button>}
              </>;
              const out = [
                <tr key={e.id} className={going ? "filled" : ""}>
                  <td><b>{label}</b>{e.note && <span className="mini sub">{e.note}</span>}
                    <span className="mini show-sm-block">{going ? `Printing${r!.by ? ` · ${r!.by}` : ""}` : "Waiting to print"}</span>
                    <span className="show-sm-block acts-sm">{actions}</span></td>
                  <td className="n">{fmt(e.ordered_qty)}</td>
                  <td className="hide-sm">{going
                    ? <><Pill cls="p-fold">Printing</Pill><span className="mini sub">since {when(r!.started_at)}{r!.by ? ` · ${r!.by}` : ""}</span></>
                    : <Pill cls="p-wait">Waiting</Pill>}</td>
                  <td className="n">{going && can
                    ? <input type="number" min={0} inputMode="numeric" value={x.qty ?? String(e.ordered_qty)} aria-label={`Good copies: ${label}`} onChange={(ev) => set(e.id, { qty: ev.target.value })} />
                    : <span className="muted">—</span>}</td>
                  <td className="n hide-sm">{going && can
                    ? <input type="number" min={0} inputMode="numeric" placeholder="0" value={x.spoilt ?? ""} aria-label={`Spoilt sheets: ${label}`} onChange={(ev) => set(e.id, { spoilt: ev.target.value })} />
                    : <span className="muted">—</span>}</td>
                  <td className="acts hide-sm">{actions}</td>
                </tr>,
              ];
              if (can && (x.open || need || (going && !e.level))) out.push(
                <tr key={"m" + e.id} className="subrow"><td colSpan={6}><div className="jobmore">
                  {(x.open || need) && <div className="grid2">
                    <label>{going ? "Meter after" : "Meter before"}{opt}<input type="number" min={0} inputMode="numeric" value={x.meter ?? ""} onChange={(ev) => set(e.id, { meter: ev.target.value })}
                      placeholder={going && r!.meter_before != null ? `Before was ${fmt(r!.meter_before)}` : "Read it off the copier"} /></label>
                    <PhotoInput id={`pm-${e.id}`} label={`Photo of the meter${opt}`} value={x.photo ?? null} onChange={(b) => set(e.id, { photo: b })} />
                  </div>}
                  {going && !e.level && <ClassSplit value={x.split ?? e.classes ?? {}} onChange={(v) => set(e.id, { split: v })} />}
                </div></td></tr>,
              );
              return out;
            }),
          ])}
        </tbody>
        <tfoot><tr>
          <td>Total</td><td className="n">{fmt(ordered)}</td><td className="hide-sm" />
          <td className="n">{fmt(ready.reduce((t, e) => t + good(e), 0))}</td><td className="hide-sm" /><td className="hide-sm" />
        </tr></tfoot>
      </table></div>
      {ready.length > 1 && <div className="movefoot">
        <span className="mini">{ready.length} classes printing · {fmt(ready.reduce((t, e) => t + good(e), 0))} good copies</span>
        <button type="button" disabled={busy} onClick={() => finish(ready)}><T>{`Send all ${ready.length} to store`}</T></button>
      </div>}
    </section>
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
