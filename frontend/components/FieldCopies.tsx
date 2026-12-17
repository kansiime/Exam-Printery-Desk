"use client";
import { useState } from "react";
import Link from "next/link";
import { EmptyCard, ErrorNote, Pill, T, useAction, useToast } from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import { fmt, when } from "@/lib/format";
import { useData } from "@/lib/session";
import { RequestMoreCopies } from "@/components/CopyRequests";
import { allocate, mergeParts, rank, split } from "@/components/StockMoves";

export type Holding = { exam: number; name: string; level: string; qty: number; price: number; numbered: boolean };
type Issue = { id: number; exam_name: string; qty: number | null; created_at: string; by: string; by_role: string; handed_at: string | null; sales_count: number | null; count_tries: number; disputed: boolean };
type PendingReturn = { id: number; exam_name: string; by: string; created_at: string; count_tries: number };
type HandedBack = { id: number; exam_name: string; sales_count: number; created_at: string; count_tries: number };
export type Field = { holding: number; sold: number; cash_held: number; debt: number; momo: number; holding_by_exam: Holding[]; pending_issues: Issue[]; pending_returns: PendingReturn[]; handed_back: HandedBack[] };

/** The sales person's copies: what the store gave them, what they hand back, and the counts on both. */
export function FieldCopies() {
  const sum = useData<Field>("summary/field");
  const reload = sum.reload;
  const s = sum.data;
  return (
    <>
      <ErrorNote error={sum.error} />
      <p className="pagelead">Copies you <b>collect</b> from the store and copies you <b>hand back</b>. Record sales on the <Link href="/field">Sell</Link> page.</p>
      <section className="block"><h3>Copies issued to you</h3>
        {s && <IssuedToYou issues={s.pending_issues} onDone={reload} />}
        {s && !s.pending_issues.length && <EmptyCard icon="box">Nothing to collect. When the store keeper or the owner gives you copies, they appear here for you to count.</EmptyCard>}
      </section>
      {!!(s?.pending_returns?.length || s?.handed_back?.length) && (
        <section className="block"><h3>Copies you handed back</h3>
          <HandedBackTable handed={s.handed_back ?? []} toConfirm={s.pending_returns} onDone={reload} />
        </section>
      )}



      {!!s?.holding_by_exam.length && <HandBack holding={s.holding_by_exam} onDone={reload} />}
      <RequestMoreCopies who="sales" />
    </>
  );
}

/** The sales person's own count of copies they handed back to the store (blind: they don't see the store's number). */
function HandBack({ holding, onDone }: { holding: Holding[]; onDone: () => void }) {
  const { busy, run } = useAction();
  const [qty, setQty] = useState<Record<string, string>>({});
  const n = (key: string) => Math.max(0, Math.floor(Number(qty[key] || 0)));
  const rows = mergeParts(holding.map((h) => ({ id: h.exam, name: h.name, avail: h.qty }))).map((m) => ({ ...m, qty: m.avail }));
  const groups = new Map<string, typeof rows>();
  for (const r of rows) groups.set(r.group, [...(groups.get(r.group) ?? []), r]);
  const picked = rows.filter((r) => n(r.key) > 0);
  const total = picked.reduce((t, r) => t + n(r.key), 0);
  const held = rows.reduce((t, r) => t + r.qty, 0);
  const over = rows.find((r) => n(r.key) > r.qty);
  return (
    <section className="panel stockmoves"><h3>Hand back copies</h3>
      <p className="mini" style={{ margin: 0 }}>Bringing unsold copies back to the store? Count each class, give them to the store keeper, then tap “Handed over”. Leave a class empty to keep it. The store keeper counts them too, without seeing your numbers.</p>
      <form onSubmit={async (e) => {
        e.preventDefault();
        const ok = await run(() => api("returns/hand-back", { body: { rows: picked.flatMap((r) => allocate(r.parts, n(r.key)).map((a) => ({ exam: a.id, counted: a.qty }))) } }),
          `Handed over ${fmt(total)} copies. The store keeper now counts them.`);
        if (ok) { setQty({}); onDone(); }
      }}>
        <div className="tablewrap"><table className="movetable">
          <thead><tr><th>Class</th><th className="n">You hold</th>
            <th className="n"><span className="hide-sm">Copies you hand back</span><span className="show-sm">Back</span></th>
            <th className="n hide-sm">You keep</th></tr></thead>
          <tbody>
            {[...groups.entries()].map(([g, rs]) => [
              <tr key={"g" + g} className="grp"><td colSpan={4}>{g}</td></tr>,
              ...rs.sort((a, b) => rank(a.cls) - rank(b.cls)).map((r) => {
                const v = n(r.key), bad = v > r.qty;
                return (
                  <tr key={r.key} className={v ? "filled" : ""}>
                    <td><b>{r.cls}</b>{r.parts.length > 1 && <span className="mini orders"> · {r.parts.length} orders</span>}</td>
                    <td className="n">{fmt(r.qty)}</td>
                    <td className="n"><input type="number" min={0} inputMode="numeric" placeholder="0" value={qty[r.key] ?? ""} className={bad ? "bad" : ""}
                      aria-label={`Copies you hand back: ${r.group} ${r.cls}`} onChange={(e) => setQty({ ...qty, [r.key]: e.target.value })} /></td>
                    <td className={`n hide-sm ${bad ? "bad" : "muted"}`}>{fmt(r.qty - v)}</td>
                  </tr>
                );
              }),
            ])}
          </tbody>
          <tfoot><tr><td>Total</td><td className="n">{fmt(held)}</td><td className="n">{fmt(total)}</td><td className="n hide-sm">{fmt(held - total)}</td></tr></tfoot>
        </table></div>
        <div className="movefoot">
          <span className={`mini ${over ? "badtext" : ""}`}>{over ? `${over.cls}: you hold only ${fmt(over.qty)} copies.`
            : picked.length ? `${picked.length} class${picked.length > 1 ? "es" : ""} · ${fmt(total)} copies back to the store` : "Type a number in at least one class."}</span>
          <button disabled={busy || !total || !!over}><T>{total ? `Handed over ${fmt(total)} copies` : "Handed over"}</T></button>
        </div>
      </form>
    </section>
  );
}

/** Copies the store gave this person: one card to collect, one table to count, and any the owner must decide. */
function IssuedToYou({ issues, onDone }: { issues: Issue[]; onDone: () => void }) {
  const collect = issues.filter((x) => !x.handed_at && !x.disputed);
  const count = issues.filter((x) => x.handed_at && !x.disputed);
  const decide = issues.filter((x) => x.disputed);
  const givers = [...new Set(collect.map((x) => x.by))];
  return (
    <>
      {!!collect.length && (
        <div className="ticket">
          <div className="head"><div className="t"><div className="no">GIVEN BY {givers.join(", ").toUpperCase()}</div><h3>{collect.length} class{collect.length > 1 ? "es" : ""} to collect</h3></div><Pill cls="p-fold">Collect at the store</Pill></div>
          <span className="mini">Go to the store to collect them. Once the store keeper taps “Handed over”, a counting table appears here.</span>
          <div className="chips">{collect.map((x) => <span key={x.id} className="chip">{x.exam_name}</span>)}</div>
          <div><button type="button" className="ghost" onClick={onDone}>Check again</button></div>
        </div>
      )}
      {!!count.length && <CountReceived issues={count} onDone={onDone} />}
      {decide.map((x) => <IssueTicket key={x.id} x={x} onDone={onDone} />)}
    </>
  );
}

/** Count everything handed over in one table. Each class becomes yours when your count matches. */
function CountReceived({ issues, onDone }: { issues: Issue[]; onDone: () => void }) {
  const { busy, run } = useAction();
  const toast = useToast();
  const [qty, setQty] = useState<Record<number, string>>({});
  const rows = issues.map((x) => ({ x, ...split(x.exam_name) }));
  const groups = new Map<string, typeof rows>();
  for (const r of rows) groups.set(r.group, [...(groups.get(r.group) ?? []), r]);
  const filled = rows.filter((r) => qty[r.x.id] !== undefined && qty[r.x.id] !== "");
  const again = rows.filter((r) => r.x.count_tries > 0).length;
  const allAgain = again === rows.length && again > 1;
  return (
    <section className="panel stockmoves"><h3>Count the copies you received</h3>
      <p className="mini" style={{ margin: 0 }}>Count each class in front of the store keeper and type what you counted. You don&apos;t see the number issued; a class becomes yours when your count matches.</p>
      {!!again && <div className="banner bad" style={{ margin: 0 }}>{allAgain
        ? <><b>None of your counts matched.</b> Before counting again, check with the store keeper that you have the right bundle for each class. Then count each class together. If a class still doesn&apos;t match, the owner decides.</>
        : <><b>{again} class{again > 1 ? "es" : ""} didn&apos;t match.</b> Count {again > 1 ? "them" : "it"} again together with the store keeper. If it still doesn&apos;t match, the owner decides.</>}
        <div className="mini" style={{ marginTop: 4 }}>This is your last try: a second count that doesn&apos;t match goes to the owner.</div></div>}
      <form onSubmit={async (e) => {
        e.preventDefault();
        let matched = 0; const differ: string[] = []; const owner: string[] = [];
        const ok = await run(async () => {
          for (const r of filled) {
            try {
              const res = await api<{ matched?: boolean; disputed?: boolean }>(`issues/${r.x.id}/accept`, { body: { counted: Number(qty[r.x.id]) } });
              if (res?.disputed) owner.push(r.cls); else matched++;
            } catch (err) {
              if (err instanceof ApiError && err.status === 400 && (err.fields.counted || "").startsWith("Your count doesn")) differ.push(r.cls);
              else throw err;
            }
          }
        });
        if (!ok) { onDone(); return; }
        const parts = [matched && `${matched} class${matched > 1 ? "es" : ""} matched and ${matched > 1 ? "are" : "is"} now yours.`,
          differ.length && `Count again with the store keeper: ${differ.join(", ")}.`,
          owner.length && `Sent to the owner to decide: ${owner.join(", ")}.`].filter(Boolean);
        toast(parts.join(" ")); setQty({}); onDone();
      }}>
        <div className="tablewrap"><table className="movetable">
          <thead><tr><th>Class</th><th className="hide-sm">Given</th><th className="n hide-sm">Last time</th><th className="n">You counted</th></tr></thead>
          <tbody>
            {[...groups.entries()].map(([g, rs]) => [
              <tr key={"g" + g} className="grp"><td colSpan={4}>{g}</td></tr>,
              ...rs.sort((a, b) => rank(a.cls) - rank(b.cls)).map((r) => (
                <tr key={r.x.id} className={qty[r.x.id] ? "filled" : ""}>
                  <td><b>{r.cls}</b>{r.x.count_tries > 0 && <span className="againtag">count again</span>}</td>
                  <td className="hide-sm mini">{when(r.x.created_at)} by {r.x.by}</td>
                  <td className="n hide-sm muted">{r.x.count_tries > 0 && r.x.sales_count != null ? <s>{fmt(r.x.sales_count)}</s> : "—"}</td>
                  <td className="n"><input type="number" min={0} inputMode="numeric" placeholder="—" value={qty[r.x.id] ?? ""} className={r.x.count_tries > 0 && !qty[r.x.id] ? "bad" : ""}
                    aria-label={`Copies you counted: ${r.group} ${r.cls}`} onChange={(e) => setQty({ ...qty, [r.x.id]: e.target.value })} /></td>
                </tr>
              )),
            ])}
          </tbody>
        </table></div>
        <div className="movefoot">
          <span className="mini">{filled.length ? `${filled.length} of ${rows.length} classes counted` : "Type what you counted for each class. You can count some now and the rest later."}</span>
          <button disabled={busy || !filled.length}><T>{filled.length ? `Confirm ${filled.length} count${filled.length > 1 ? "s" : ""}` : "Confirm my counts"}</T></button>
        </div>
      </form>
    </section>
  );
}

function IssueTicket({ x, onDone }: { x: Issue; onDone: () => void }) {
  const { busy, run } = useAction();
  const toast = useToast();
  const [again, setAgain] = useState(x.count_tries > 0);
  const fromBoss = !!x.by_role && x.by_role !== "store";
  if (x.disputed) return (
    <div className="ticket">
      <div className="head"><div className="t"><div className="no">GIVEN {when(x.created_at).toUpperCase()} BY {x.by.toUpperCase()}</div><h3>{x.exam_name}</h3></div><Pill cls="p-bad">Waiting for owner</Pill></div>
      <span className="mini">Your count still didn&apos;t match after counting again, so the owner will decide the right number. You can&apos;t sell these copies until then.</span>
    </div>
  );
  if (!x.handed_at) return (
    <div className="ticket">
      <div className="head"><div className="t"><div className="no">GIVEN {when(x.created_at).toUpperCase()} BY {x.by.toUpperCase()}</div><h3>{x.exam_name}</h3></div><Pill cls="p-fold">Collect at the store</Pill></div>
      <span className="mini">{x.by} gave you these copies. Go to the store to collect them. Once the store keeper taps “Handed over”, count them there and enter your count here.</span>
      <div><button type="button" className="ghost" onClick={onDone}>Check again</button></div>
    </div>
  );
  return (
    <div className="ticket">
      <div className="head"><div className="t"><div className="no">GIVEN {when(x.created_at).toUpperCase()} BY {x.by.toUpperCase()}</div><h3>{x.exam_name}</h3></div>
        {again ? <Pill cls="p-bad">Count again</Pill> : <Pill cls="p-fold">Count them</Pill>}</div>
      {again && <div className="banner bad" style={{ margin: 0 }}><b>Your count didn&apos;t match what was issued.</b> Nothing was accepted. Count the copies again together with the store keeper, then enter the new count. If it still doesn&apos;t match, the owner will decide.</div>}
      {!again && fromBoss && <span className="mini">The store keeper has handed them over. Count them now, in front of the store keeper.</span>}
      <form className="row" onSubmit={async (e) => {
        e.preventDefault();
        const form = e.currentTarget;
        const counted = Number(new FormData(form).get("counted"));
        let res: { matched?: boolean; disputed?: boolean } | null = null;
        const ok = await run(async () => {
          try { res = await api(`issues/${x.id}/accept`, { body: { counted } }); }
          catch (err) {
            if (err instanceof ApiError && err.status === 400 && (err.fields.counted || "").startsWith("Your count doesn")) { setAgain(true); form.reset(); res = { matched: false }; return; }
            throw err;
          }
        });
        if (!ok) return;
        const r = res as { matched?: boolean; disputed?: boolean } | null;
        if (r?.disputed) { toast("Still doesn't match. Sent to the owner to decide."); onDone(); }
        else if (r?.matched === false) toast("Count doesn't match. Count again together with the store keeper.");
        else { toast("Your count matches. The copies are now yours."); onDone(); }
      }}>
        <input name="counted" type="number" min={0} inputMode="numeric" required placeholder="How many did you count?" style={{ maxWidth: 220 }} aria-label="Copies you counted" />
        <button disabled={busy}><T>Confirm my count</T></button>
      </form>
      <span className="mini">Count every copy yourself. The copies become yours only when your count matches what was issued.</span>
    </div>
  );
}

/** Every return in one table, class by class: copies you handed over (waiting for the store keeper's blind count)
 *  and copies the store keeper took back (waiting for your count). */
function HandedBackTable({ handed, toConfirm, onDone }: { handed: HandedBack[]; toConfirm: PendingReturn[]; onDone: () => void }) {
  const { busy, run } = useAction();
  const toast = useToast();
  const [qty, setQty] = useState<Record<number, string>>({});
  const [again, setAgain] = useState<Record<number, boolean>>({});
  type Row = { id: number; group: string; cls: string; at: string; who: string; mine?: number; tries: number; input: boolean };
  const rows: Row[] = [
    ...handed.map((x) => ({ id: x.id, ...split(x.exam_name), at: x.created_at, who: "You handed over", mine: x.sales_count, tries: x.count_tries, input: false })),
    ...toConfirm.map((x) => ({ id: x.id, ...split(x.exam_name), at: x.created_at, who: x.by ? `Taken back by ${x.by}` : "Taken back", tries: x.count_tries, input: true })),
  ];
  const groups = new Map<string, Row[]>();
  for (const r of rows) groups.set(r.group, [...(groups.get(r.group) ?? []), r]);
  const filled = rows.filter((r) => r.input && qty[r.id] !== undefined && qty[r.id] !== "");
  const inputs = rows.filter((r) => r.input).length;
  const waitingMismatch = rows.filter((r) => !r.input && r.tries > 0).length;
  const recount = rows.filter((r) => r.input && (r.tries > 0 || again[r.id])).length;
  return (
    <section className="panel stockmoves">
      <p className="mini" style={{ margin: 0 }}>{inputs
        ? "Where there is a box, count the copies the store keeper took back and type your count. You don't see their number; the return is done when the counts match."
        : "The store keeper counts each class without seeing your number. The return is done when the counts match."}</p>
      {!!(waitingMismatch || recount) && <div className="banner bad" style={{ margin: 0 }}>
        <b>{waitingMismatch + recount} class{waitingMismatch + recount > 1 ? "es" : ""} didn&apos;t match.</b> Count {waitingMismatch + recount > 1 ? "them" : "it"} again together with the store keeper. If it still doesn&apos;t match, the owner decides.</div>}
      <form onSubmit={async (e) => {
        e.preventDefault();
        let matched = 0; const differ: string[] = []; const owner: string[] = []; const missed: Record<number, boolean> = {};
        const ok = await run(async () => {
          for (const r of filled) {
            try {
              const res = await api<{ matched?: boolean; disputed?: boolean }>(`returns/${r.id}/confirm`, { body: { counted: Number(qty[r.id]) } });
              if (res?.disputed) owner.push(r.cls); else if (res?.matched === false) { differ.push(r.cls); missed[r.id] = true; } else matched++;
            } catch (err) {
              if (err instanceof ApiError && err.status === 400 && (err.fields.counted || "").startsWith("Your count doesn")) { differ.push(r.cls); missed[r.id] = true; }
              else throw err;
            }
          }
        });
        if (!ok) { onDone(); return; }
        setAgain({ ...again, ...missed });
        toast([matched && `${matched} return${matched > 1 ? "s" : ""} done: the counts match.`,
          differ.length && `Count again with the store keeper: ${differ.join(", ")}.`,
          owner.length && `Sent to the owner to decide: ${owner.join(", ")}.`].filter(Boolean).join(" "));
        setQty({}); onDone();
      }}>
        <div className="tablewrap"><table className="movetable">
          <thead><tr><th>Class</th><th className="hide-sm">When</th><th className="hide-sm">Status</th><th className="n">Your count</th></tr></thead>
          <tbody>
            {[...groups.entries()].map(([g, rs]) => [
              <tr key={"g" + g} className="grp"><td colSpan={4}>{g}</td></tr>,
              ...rs.sort((a, b) => rank(a.cls) - rank(b.cls) || a.at.localeCompare(b.at)).map((r) => {
                const bad = r.tries > 0 || again[r.id];
                return (
                  <tr key={(r.input ? "c" : "h") + r.id} className={qty[r.id] ? "filled" : ""}>
                    <td><b>{r.cls}</b>{bad && <span className="againtag">count again</span>}
                      <span className="mini show-sm-block">{r.input ? "Type your count" : "Waiting for the store keeper"}</span></td>
                    <td className="hide-sm mini">{r.who} {when(r.at)}</td>
                    <td className="hide-sm">{r.input
                      ? <Pill cls={bad ? "p-bad" : "p-fold"}>{bad ? "Count again" : "Your count needed"}</Pill>
                      : <Pill cls={bad ? "p-bad" : "p-fold"}>{bad ? "Count again together" : "Waiting for the store keeper"}</Pill>}</td>
                    <td className="n">{r.input
                      ? <input type="number" min={0} inputMode="numeric" placeholder="—" value={qty[r.id] ?? ""} className={bad && !qty[r.id] ? "bad" : ""}
                          aria-label={`Copies you handed back: ${r.group} ${r.cls}`} onChange={(e) => setQty({ ...qty, [r.id]: e.target.value })} />
                      : <b>{fmt(r.mine ?? 0)}</b>}</td>
                  </tr>
                );
              }),
            ])}
          </tbody>
          <tfoot><tr><td>Total</td><td className="hide-sm" /><td className="hide-sm" />
            <td className="n">{fmt(rows.reduce((t, r) => t + (r.input ? Number(qty[r.id] || 0) : r.mine ?? 0), 0))}</td></tr></tfoot>
        </table></div>
        {!!inputs && <div className="movefoot">
          <span className="mini">{filled.length ? `${filled.length} count${filled.length > 1 ? "s" : ""} to confirm` : "Type what you counted. You can do some now and the rest later."}</span>
          <button disabled={busy || !filled.length}><T>Confirm my counts</T></button>
        </div>}
      </form>
    </section>
  );
}

