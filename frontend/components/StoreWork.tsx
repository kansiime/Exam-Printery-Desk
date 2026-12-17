"use client";
import { useState } from "react";
import Link from "next/link";
import { Pill, T, useAction, useToast } from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import { fmt, when } from "@/lib/format";
import { useData } from "@/lib/session";
import { ClassSplit, type Split, splitBody } from "@/components/ClassSplit";
import { rank, split as splitName } from "@/components/StockMoves";

export type StoreExam = { id: number; name: string; level: string; numbered: boolean; counted: number | null; issued: number | null; returned: number | null; in_store: number | null;
  final_count?: boolean; to_count: boolean; printed_at: string | null; disputed?: boolean; count_again?: boolean; last_try?: number | null };
export type StoreSummary = { printing: { exam: string; started_at: string; printer: string }[]; exams: StoreExam[]; sales: { id: number; name: string; cash_held: number; holding: Record<string, number> }[] };
export type Move = { id: number; exam_name: string; sales_name: string; qty: number; serials: string; created_at: string; by?: string; by_role?: string; handed_at?: string | null; handed_by_name?: string; counted_at?: string | null; exam?: number; accepted_at?: string | null; sales_count?: number | null; disputed?: boolean; count_tries?: number; store_try?: number | null };

/** What the store pages share: stock, issues and returns, and the work waiting on each page. */
export function useStoreData() {
  const sum = useData<StoreSummary>("summary/store");
  const issues = useData<Move[]>("issues");
  const returns = useData<Move[]>("returns");
  const reload = () => { sum.reload(); issues.reload(); returns.reload(); };
  const toCountBack = (returns.data ?? []).filter((x) => !x.counted_at && !x.accepted_at && !x.disputed);
  const toHand = (issues.data ?? []).filter((x) => x.by_role && x.by_role !== "store" && !x.accepted_at && !x.disputed);
  return { sum, issues, returns, reload, exams: sum.data?.exams ?? [], sales: sum.data?.sales ?? [], toCountBack, toHand };
}

/** A short pointer on one store page to work waiting on another. */
export function WaitingElsewhere({ items }: { items: { count: number; text: string; href: string; go: string }[] }) {
  const shown = items.filter((x) => x.count > 0);
  if (!shown.length) return null;
  return (
    <div className="waitlinks">
      {shown.map((x) => <Link key={x.href + x.text} href={x.href} className="waitlink"><b>{fmt(x.count)}</b> {x.count === 1 ? "lot" : "lots"} {x.text}<span>{x.go} →</span></Link>)}
    </div>
  );
}

export function CountBack({ x, exam, onDone }: { x: Move; exam?: StoreExam; onDone: () => void }) {
  const { busy, run } = useAction();
  const toast = useToast();
  const [again, setAgain] = useState((x.count_tries ?? 0) > 0);
  const [split, setSplit] = useState<Split>({});
  return (
    <div className="ticket">
      <div className="head"><div className="t"><div className="no">HANDED BACK {when(x.created_at).toUpperCase()} BY {x.sales_name.toUpperCase()}</div><h3>{x.exam_name}</h3></div>
        {again ? <Pill cls="p-bad">Count again</Pill> : <Pill cls="p-fold">Count them</Pill>}</div>
      {again && <div className="banner bad" style={{ margin: 0 }}><b>Your count didn&apos;t match {x.sales_name}&apos;s.</b> Nothing was saved. Count the copies again together, then enter the new count. If it still doesn&apos;t match, the owner will decide.</div>}
      <form className="row" style={{ gap: 8, alignItems: "flex-end", flexWrap: "wrap" }} onSubmit={async (e) => {
        e.preventDefault();
        const form = e.currentTarget, f = new FormData(form);
        let res: { matched?: boolean; disputed?: boolean } | null = null;
        const ok = await run(async () => {
          try { res = await api(`returns/${x.id}/count`, { body: { qty: Number(f.get("qty")), serials: f.get("serials") || "", classes: exam && !exam.level ? splitBody(split) : undefined } }); }
          catch (err) {
            if (err instanceof ApiError && err.status === 400 && (err.fields.qty || "").startsWith("Your count doesn")) { setAgain(true); form.reset(); res = { matched: false }; return; }
            throw err;
          }
        });
        if (!ok) return;
        const r = res as { matched?: boolean; disputed?: boolean } | null;
        if (r?.disputed) { toast("Still doesn't match. Sent to the owner to decide."); onDone(); }
        else if (r?.matched === false) toast(`Count doesn't match. Count again together with ${x.sales_name}.`);
        else { toast("Counts match. The copies are back in the store."); onDone(); }
      }}>
        <label style={{ flex: "1 1 140px" }}>Copies you counted<input name="qty" type="number" min={0} inputMode="numeric" required /></label>
        {exam?.numbered && <label style={{ flex: "1 1 160px" }}>Serial numbers<input name="serials" required placeholder="e.g. 031-040" /></label>}
        <button disabled={busy}><T>Save my count</T></button>
      </form>
      {exam && !exam.level && <ClassSplit value={split} onChange={setSplit} totalName="qty" />}
    </div>
  );
}

export function HandOver({ x, onDone }: { x: Move; onDone: () => void }) {
  const { busy, run } = useAction();
  return (
    <div className="row" style={{ gap: 10, alignItems: "center", flexWrap: "wrap" }}>
      <span className="mini grow">When {x.sales_name} comes, give them the {fmt(x.qty)} copies, then tap “Handed over”. {x.sales_name} then counts them in front of you.</span>
      <button disabled={busy} onClick={() => run(() => api(`issues/${x.id}/handover`, { body: {} }), `Handed over. ${x.sales_name} can now count them.`).then((ok) => { if (ok) onDone(); })}><T>Handed over</T></button>
    </div>
  );
}

export function issuePill(x: Move) {
  if (x.accepted_at) return <Pill cls="p-ready">Counted and accepted</Pill>;
  if (x.disputed) return <Pill cls="p-bad">Waiting for owner</Pill>;
  if ((x.count_tries ?? 0) > 0) return <Pill cls="p-bad">Counts differ: count again together</Pill>;
  if (!x.handed_at) return <Pill cls="p-fold">To hand over</Pill>;
  return <Pill cls="p-fold">{`Waiting for ${x.sales_name}'s count`}</Pill>;
}

type CountRow = { id: number; group: string; cls: string; sub?: string; again: boolean; last?: number | null };

/** One table to type several blind counts, then one button. send() returns "ok", "again" or "owner" per row. */
export function CountTable({ title, intro, rows, groupBy, send, onDone, againNote }: {
  title: string; intro: string; rows: CountRow[]; groupBy?: (r: CountRow) => string;
  send: (id: number, qty: number) => Promise<"ok" | "again" | "owner">; onDone: () => void; againNote: string;
}) {
  const { busy, run } = useAction();
  const toast = useToast();
  const [qty, setQty] = useState<Record<number, string>>({});
  const key = groupBy ?? ((r: CountRow) => r.group);
  const groups = new Map<string, CountRow[]>();
  for (const r of rows) groups.set(key(r), [...(groups.get(key(r)) ?? []), r]);
  const filled = rows.filter((r) => (qty[r.id] ?? "") !== "");
  const again = rows.filter((r) => r.again).length;
  const showLast = rows.some((r) => r.again && r.last != null);
  const cols = showLast ? 4 : 3;
  return (
    <section className="panel stockmoves"><h3>{title}</h3>
      <p className="mini" style={{ margin: 0 }}>{intro}</p>
      {!!again && <div className="banner bad" style={{ margin: 0 }}><b>{again === rows.length && again > 1 ? "None of your counts matched." : `${again} count${again > 1 ? "s" : ""} didn't match.`}</b> {againNote}
        <div className="mini" style={{ marginTop: 4 }}>This is the last try: a second count that doesn&apos;t match goes to the owner.</div></div>}
      <form onSubmit={async (e) => {
        e.preventDefault();
        let okN = 0; const differ: string[] = []; const owner: string[] = [];
        const ok = await run(async () => {
          for (const r of filled) {
            const res = await send(r.id, Number(qty[r.id]));
            if (res === "ok") okN++; else if (res === "again") differ.push(r.cls); else owner.push(r.cls);
          }
        });
        if (!ok) { onDone(); return; }
        toast([okN && `${okN} count${okN > 1 ? "s" : ""} matched.`, differ.length && `Count again: ${differ.join(", ")}.`,
          owner.length && `Sent to the owner to decide: ${owner.join(", ")}.`].filter(Boolean).join(" "));
        setQty({}); onDone();
      }}>
        <div className="tablewrap"><table className="movetable">
          <thead><tr><th>Class</th><th className="hide-sm">{rows.some((r) => r.sub) ? "Details" : ""}</th>{showLast && <th className="n hide-sm">Last time</th>}<th className="n">You counted</th></tr></thead>
          <tbody>
            {[...groups.entries()].map(([g, rs]) => [
              <tr key={"g" + g} className="grp"><td colSpan={cols}>{g}</td></tr>,
              ...rs.sort((a, b) => a.group.localeCompare(b.group) || rank(a.cls) - rank(b.cls)).map((r) => (
                <tr key={r.id} className={qty[r.id] ? "filled" : ""}>
                  <td><b>{r.cls}</b>{key(r) !== r.group && <span className="mini"> · {r.group}</span>}{r.again && <span className="againtag">count again</span>}</td>
                  <td className="hide-sm mini">{r.sub}</td>
                  {showLast && <td className="n hide-sm muted">{r.again && r.last != null ? <s>{fmt(r.last)}</s> : "—"}</td>}
                  <td className="n"><input type="number" min={0} inputMode="numeric" placeholder="—" value={qty[r.id] ?? ""} className={r.again && !qty[r.id] ? "bad" : ""}
                    aria-label={`You counted: ${r.group} ${r.cls}`} onChange={(e) => setQty({ ...qty, [r.id]: e.target.value })} /></td>
                </tr>
              )),
            ])}
          </tbody>
        </table></div>
        <div className="movefoot">
          <span className="mini">{filled.length ? `${filled.length} of ${rows.length} counted` : "Type what you counted. You can do some now and the rest later."}</span>
          <button disabled={busy || !filled.length}><T>{filled.length ? `Confirm ${filled.length} count${filled.length > 1 ? "s" : ""}` : "Confirm counts"}</T></button>
        </div>
      </form>
    </section>
  );
}

const mismatch = (err: unknown) => err instanceof ApiError && err.status === 400 && (err.fields.qty || "").startsWith("Your count doesn");

/** Copies sales people handed back: one table, grouped by sales person. */
export function CountBackTable({ items, onDone }: { items: Move[]; onDone: () => void }) {
  return <CountTable title="Copies handed back to count" onDone={onDone}
    intro="Count each class the sales person handed back, without seeing their number. A return is done when the counts match."
    againNote="Count those classes again together with the sales person. If it still doesn't match, the owner decides."
    rows={items.map((x) => ({ id: x.id, ...splitName(x.exam_name), sub: `Handed back ${when(x.created_at)}`, again: (x.count_tries ?? 0) > 0, last: x.store_try }))}
    groupBy={(r) => `From ${items.find((x) => x.id === r.id)?.sales_name ?? ""}`}
    send={async (id, qty) => {
      try { const res = await api<{ disputed?: boolean }>(`returns/${id}/count`, { body: { qty } }); return res?.disputed ? "owner" : "ok"; }
      catch (err) { if (mismatch(err)) return "again"; throw err; }
    }} />;
}

/** Copies the owner or a manager gave out: hand each sales person's lot over with one tap. */
export function HandOverTable({ items, onDone, canHand = true }: { items: Move[]; onDone: () => void; canHand?: boolean }) {
  const { busy, run } = useAction();
  const people = new Map<string, Move[]>();
  for (const x of items) people.set(x.sales_name, [...(people.get(x.sales_name) ?? []), x]);
  return (
    <section className="panel stockmoves"><h3>Copies to hand over</h3>
      <p className="mini" style={{ margin: 0 }}>The owner or a manager gave these copies. When the sales person comes, give them the copies and tap “Handed over”. They then count them in front of you.</p>
      {[...people.entries()].map(([name, xs]) => {
        const waiting = xs.filter((x) => !x.handed_at);
        const total = waiting.reduce((t, x) => t + x.qty, 0);
        return (
          <div key={name} className="tablewrap"><table className="movetable">
            <thead><tr><th>For {name}</th><th className="hide-sm">Given by</th><th className="n">Copies</th><th className="n">Status</th></tr></thead>
            <tbody>
              {xs.sort((a, b) => a.exam_name.localeCompare(b.exam_name) || rank(splitName(a.exam_name).cls) - rank(splitName(b.exam_name).cls)).map((x) => {
                const n = splitName(x.exam_name);
                return (
                  <tr key={x.id}>
                    <td><b>{n.cls}</b> <span className="mini">· {n.group}</span></td>
                    <td className="hide-sm mini">{x.by} · {when(x.created_at)}</td>
                    <td className="n"><b>{fmt(x.qty)}</b></td>
                    <td className="n">{!x.handed_at ? <span className="mini">To hand over</span>
                      : (x.count_tries ?? 0) > 0 ? <span className="badtext">Count again together</span>
                      : <span className="mini">Handed over · {name} counting</span>}</td>
                  </tr>
                );
              })}
            </tbody>
            {!!waiting.length && <tfoot><tr><td colSpan={2}>{waiting.length} class{waiting.length > 1 ? "es" : ""} to hand over</td><td className="n">{fmt(total)}</td>
              <td className="n">{canHand ? <button type="button" disabled={busy} onClick={() => run(async () => { for (const x of waiting) await api(`issues/${x.id}/handover`, { body: {} }); },
                `Handed over to ${name}. They can now count them.`).then((ok) => { if (ok) onDone(); })}><T>{`Handed over to ${name.split(" ")[0]}`}</T></button> : <span className="mini">The store keeper hands them over</span>}</td></tr></tfoot>}
          </table></div>
        );
      })}
    </section>
  );
}

/** Every hand-out of copies, newest first, as one table: date, sales person, class, copies, who gave them and where it stands. */
export function IssuedTable({ issues, act }: { issues: Move[]; act?: (x: Move) => React.ReactNode }) {
  const [who, setWho] = useState("");
  const [shown, setShown] = useState(25);
  const people = [...new Set(issues.map((x) => x.sales_name))].sort();
  const rows = issues.filter((x) => !who || x.sales_name === who).sort((a, b) => b.created_at.localeCompare(a.created_at));
  const total = rows.reduce((t, x) => t + (x.qty ?? 0), 0);
  return (
    <section className="panel stockmoves">
      <div className="toprow">
        <label>Sales person<select value={who} onChange={(e) => { setWho(e.target.value); setShown(25); }}>
          <option value="">Everyone</option>{people.map((p) => <option key={p} value={p}>{p}</option>)}
        </select></label>
        <span className="mini">{fmt(rows.length)} hand-out{rows.length === 1 ? "" : "s"} · {fmt(total)} copies{who ? ` to ${who}` : ""}</span>
      </div>
      {!rows.length ? <p className="mini" style={{ margin: 0 }}>No copies given out yet.</p> : (
        <div className="tablewrap"><table className="movetable issuedtable">
          <thead><tr><th className="hide-sm">Date</th><th>Class</th><th className="hide-sm">Sales person</th><th className="n">Copies</th><th className="hide-sm">Status</th>{act && <th className="hide-sm" />}</tr></thead>
          <tbody>
            {rows.slice(0, shown).map((x) => {
              const { group, cls } = splitName(x.exam_name);
              return (
                <tr key={x.id}>
                  <td className="hide-sm mini">{when(x.created_at)}</td>
                  <td><b>{cls}</b><span className="mini sub">{group}</span>
                    <span className="mini show-sm-block">{when(x.created_at)} · {x.sales_name} · {x.accepted_at ? "accepted" : x.disputed ? "waiting for owner" : "not yet accepted"}</span></td>
                  <td className="hide-sm">{x.sales_name}</td>
                  <td className="n"><b>{fmt(x.qty ?? 0)}</b></td>
                  <td className="hide-sm">{issuePill(x)}{x.by_role && x.by_role !== "store" && <span className="mini sub">given by {x.by}</span>}</td>
                  {act && <td className="hide-sm">{act(x)}</td>}
                </tr>
              );
            })}
          </tbody>
          <tfoot><tr><td className="hide-sm">Total</td><td><span className="show-sm">Total</span></td><td className="hide-sm" /><td className="n">{fmt(total)}</td><td className="hide-sm" />{act && <td className="hide-sm" />}</tr></tfoot>
        </table></div>
      )}
      {rows.length > shown && <div><button type="button" className="ghost" onClick={() => setShown(shown + 25)}>Show more ({fmt(rows.length - shown)} left)</button></div>}
    </section>
  );
}
