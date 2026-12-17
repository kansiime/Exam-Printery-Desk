"use client";
import { Fragment, useState } from "react";
import { Shell } from "@/components/Shell";
import { CancelOrReport, EmptyCard, ErrorNote, Feed, PageHead, Pill, T, useAction, useToast } from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import { fmt, when } from "@/lib/format";
import { type Me, useData } from "@/lib/session";
import { DayClosesToConfirm } from "@/components/DayClose";
import { RequestMoreCopies } from "@/components/CopyRequests";
import { ClassSplit, type Split, splitBody } from "@/components/ClassSplit";
import { rank, split } from "@/components/StockMoves";
import { CountTable, type StoreExam, issuePill, useStoreData } from "@/components/StoreWork";

type Closing = { id: number; title: string; exams: { exam: number; label: string; state: "to_count" | "count_again" | "done"; counted_by: string }[] }[];
type Receipt = { id: number; exam_name: string; qty: number; serial_from: number | null; serial_to: number | null; created_at: string };

export default function StorePage() {
  return <Shell allow={["store", "owner"]}>{(me) => <Store me={me} />}</Shell>;
}

function Store({ me }: { me: Me }) {
  const { sum, issues, returns, reload: reloadMoves, exams, toCountBack, toHand } = useStoreData();
  const closing = useData<Closing>(me.role === "store" ? "leftover-counts" : null);
  const receipts = useData<Receipt[]>("receipts");
  const reload = () => { reloadMoves(); receipts.reload(); closing.reload(); };
  // Exams that need serial numbers or a split by class keep their own card; the rest are counted in one table.
  const foldSimple = exams.filter((e) => e.to_count && e.level && !e.numbered);
  const foldSpecial = exams.filter((e) => e.to_count && (!e.level || e.numbered));
  type MoveRow = { key: string; at: string; what: string; name: string; person: string; qty: number | null; status: React.ReactNode; act: React.ReactNode };
  const moves: MoveRow[] = [
    ...(issues.data ?? []).map((x) => ({ key: "i" + x.id, at: x.created_at, what: x.by_role && x.by_role !== "store" ? `Given by ${x.by}` : "Issued", name: x.exam_name, person: x.sales_name, qty: x.qty,
      status: issuePill(x), act: <CancelOrReport type="issue" id={x.id} onDone={reload} /> })),
    ...(returns.data ?? []).map((x) => {
      const toCount = !x.counted_at && !x.accepted_at && !x.disputed;
      return { key: "r" + x.id, at: x.created_at, what: toCount ? "Handed back" : "Returned", name: x.exam_name, person: x.sales_name, qty: toCount ? null : x.qty,
        status: toCount ? <Pill cls="p-fold">To count</Pill> : x.disputed ? <Pill cls="p-bad">Waiting for owner</Pill> : !x.accepted_at
          ? <Pill cls="p-fold">{(x.count_tries ?? 0) > 0 ? "Counts differ: count again together" : `Waiting for ${x.sales_name}'s count`}</Pill> : <Pill cls="p-ready">Back in stock</Pill>,
        act: <CancelOrReport type="return" id={x.id} onDone={reload} /> };
    }),
    ...(receipts.data ?? []).map((x) => ({ key: "c" + x.id, at: x.created_at, what: "Counted in", name: x.exam_name, person: "", qty: x.qty,
      status: x.serial_from != null ? <span className="mini">Serials {x.serial_from}–{x.serial_to}</span> : null, act: <CancelOrReport type="receipt" id={x.id} onDone={reload} /> })),
  ].sort((a, b) => b.at.localeCompare(a.at)).slice(0, 20);

  return (
    <>
      <ErrorNote error={sum.error} />
      <section className="block">
        {!foldSimple.length && <h3>Fold and count</h3>}
        {!!foldSimple.length && <CountTable title="Fold and count printed copies" onDone={reload}
          intro="Fold and count each class yourself and type what you counted. You don't see the printer's number; a class is in stock when the counts match."
          againNote="Fold and count those classes again carefully. If it still doesn't match, the owner decides."
          rows={foldSimple.map((e) => ({ id: e.id, ...split(e.name), sub: `Printed ${when(e.printed_at)}`, again: !!e.count_again, last: e.last_try }))}
          send={async (id, qty) => {
            try { const res = await api<{ disputed?: boolean }>("receipts", { body: { exam: id, qty } }); return res?.disputed ? "owner" : "ok"; }
            catch (err) { if (err instanceof ApiError && err.status === 400 && (err.fields.qty || "").startsWith("Your count doesn")) return "again"; throw err; }
          }} />}
        {foldSpecial.map((e) => <CountTicket key={e.id} exam={e} onDone={reload} />)}
        {!exams.some((e) => e.to_count) && <EmptyCard icon="box">Nothing waiting to count. Exams appear here when the printer taps “Post printed”.</EmptyCard>}
        {!!sum.data?.printing.length && (
          <div className="panel">
            <h3>Being printed now</h3>
            <Feed empty="" items={sum.data.printing.map((p, i) => ({ key: i, at: p.started_at, text: <><b>{p.exam}</b> · started by {p.printer}. It comes here once they post the count.</> }))} />
          </div>
        )}
      </section>
      {(closing.data ?? []).map((c) => <FinalCount key={c.id} c={c} onDone={reload} />)}
      <section className="block">
        <h3>Stock</h3>
        <StockTable rows={byClass(exams.filter((e) => e.counted != null))} />
      </section>
      <DayClosesToConfirm />
      {me.role === "store" && <RequestMoreCopies who="store" />}
      <section className="panel stockmoves"><h3>Recent store movements</h3>
        {!moves.length ? <p className="mini" style={{ margin: 0 }}>Counts, issues and returns appear here.</p> : (
          <div className="tablewrap"><table className="movetable issuedtable">
            <thead><tr><th>Date</th><th>What</th><th>Class</th><th className="hide-sm">Sales person</th><th className="n">Copies</th><th className="hide-sm">Status</th><th className="hide-sm" /></tr></thead>
            <tbody>{moves.map((m) => { const { group, cls } = split(m.name); return (
              <tr key={m.key}>
                <td className="mini">{when(m.at)}</td>
                <td>{m.what}</td>
                <td><b>{cls}</b><span className="mini sub">{group}</span>{m.person && <span className="mini show-sm-block">{m.person}</span>}</td>
                <td className="hide-sm">{m.person || "—"}</td>
                <td className="n"><b>{m.qty == null ? "—" : fmt(m.qty)}</b></td>
                <td className="hide-sm">{m.status}</td>
                <td className="hide-sm">{m.act}</td>
              </tr>); })}</tbody>
          </table></div>
        )}
      </section>
    </>
  );
}

/** Stock by term exam, a row per class; anything blocking a class is written out under it. */
function StockTable({ rows }: { rows: (StoreExam & { orders: number })[] }) {
  if (!rows.length) return <p className="mini">No stock yet. Printed copies appear here once you have counted them.</p>;
  const groups = new Map<string, typeof rows>();
  for (const e of rows) { const g = split(e.name).group; groups.set(g, [...(groups.get(g) ?? []), e]); }
  const sum = (rs: typeof rows, f: (e: StoreExam) => number | null) => rs.reduce((t, e) => t + (f(e) ?? 0), 0);
  return (
    <div className="examstable"><div className="tablewrap"><table className="movetable">
      <thead><tr><th>Class</th><th className="n">Counted in</th><th className="n">Issued</th><th className="n">Returned</th><th className="n">In store now</th></tr></thead>
      <tbody>
        {[...groups.entries()].map(([g, rs]) => [
          <tr key={"g" + g} className="grp"><td colSpan={4}>{g}</td><td className="n">{rs.some((e) => e.final_count) ? "" : fmt(sum(rs, (e) => e.in_store))}</td></tr>,
          ...rs.sort((a, b) => rank(split(a.name).cls) - rank(split(b.name).cls)).map((e) => {
            const low = !e.final_count && (e.in_store ?? 0) <= 0;
            return (
              <Fragment key={e.id}>
                <tr className={e.disputed || (e.in_store ?? 0) < 0 ? "problem" : ""}>
                  <td><b>{split(e.name).cls}</b>{e.orders > 1 && <span className="mini"> · {e.orders} orders</span>}</td>
                  <td className="n">{fmt(e.counted)}</td><td className="n">{fmt(e.issued)}</td><td className="n">{fmt(e.returned)}</td>
                  <td className={`n ${(e.in_store ?? 0) < 0 ? "bad" : ""}`}>{e.final_count ? <span className="mini">Final count</span> : <b>{fmt(e.in_store)}</b>}</td>
                </tr>
                {(e.disputed || e.final_count || low) && <tr className="noterow"><td colSpan={5}>
                  {e.disputed && <div className="badtext">⚠ Your count differs from the printer&apos;s. The owner decides the right number; you can&apos;t issue this class until then.</div>}
                  {e.final_count && <div className="mini">Closing the term: count the copies left without seeing the records (see “Final count” above).</div>}
                  {low && !e.disputed && <div className="mini">None left in the store.</div>}
                </td></tr>}
              </Fragment>
            );
          }),
        ])}
      </tbody>
    </table></div></div>
  );
}

/** Extra orders of the same class are added into one stock row. */
function byClass(list: StoreExam[]) {
  const map = new Map<string, StoreExam & { orders: number }>();
  const add = (a: number | null | undefined, b: number | null | undefined) => (a == null && b == null ? null : (a ?? 0) + (b ?? 0));
  for (const e of list) {
    const { group, cls } = split(e.name);
    const name = cls === "Copies" ? group : `${group} · ${cls}`;
    const r = map.get(name);
    if (!r) { map.set(name, { ...e, name, orders: 1 }); continue; }
    map.set(name, { ...r, orders: r.orders + 1, counted: add(r.counted, e.counted), issued: add(r.issued, e.issued) ?? 0, returned: add(r.returned, e.returned) ?? 0,
      in_store: add(r.in_store, e.in_store), disputed: r.disputed || e.disputed, final_count: r.final_count || e.final_count });
  }
  return [...map.values()];
}

/** Close of term: count the copies left of each class without seeing what the records say. */
function FinalCount({ c, onDone }: { c: Closing[number]; onDone: () => void }) {
  const { busy, run } = useAction();
  const [note, setNote] = useState<Record<number, string>>({});
  const left = c.exams.filter((e) => e.state !== "done").length;
  return (
    <section className="ticket">
      <div className="head">
        <div className="t"><div className="no">CLOSING THE TERM EXAM</div><h3>Final count: {c.title}</h3>
          <p className="sub">Count the copies of each class left in the store and enter what you find. You don&apos;t see the records&apos; number: count what is really there.</p></div>
        <Pill cls={left ? "p-fold" : "p-ready"}>{left ? `${left} to count` : "All counted"}</Pill>
      </div>
      {c.exams.map((e) => (
        <form key={e.exam} className="row" onSubmit={async (ev) => {
          ev.preventDefault();
          const form = ev.currentTarget, f = new FormData(form);
          let res: { matched: boolean; detail?: string } | null = null;
          const ok = await run(async () => { res = await api("leftover-counts", { body: { exam: e.exam, counted: Number(f.get("counted")) } }); });
          if (ok && res) {
            const r: { matched: boolean; detail?: string } = res;
            setNote((n) => ({ ...n, [e.exam]: r.matched ? "Counted. It matches." : r.detail ?? "It doesn't match. Count again." }));
            form.reset();
            onDone();
          }
        }}>
          <b className="grow">{e.label}</b>
          {e.state === "done" ? <Pill cls="p-ready">Counted{e.counted_by ? ` by ${e.counted_by}` : ""}</Pill>
            : e.state === "count_again" ? <Pill cls="p-bad">Copies moved since the count: count again</Pill> : <Pill cls="p-fold">To count</Pill>}
          <input name="counted" type="number" min={0} inputMode="numeric" required placeholder="Copies left" style={{ width: 130 }} />
          <button disabled={busy}><T>{e.state === "done" ? "Count again" : "Save count"}</T></button>
          {note[e.exam] && <span className="mini" style={{ flexBasis: "100%" }}>{note[e.exam]}</span>}
        </form>
      ))}
    </section>
  );
}

function CountTicket({ exam, onDone }: { exam: StoreExam; onDone: () => void }) {
  const { busy, run } = useAction();
  const toast = useToast();
  const [split, setSplit] = useState<Split>({});
  const [again, setAgain] = useState(!!exam.count_again);
  return (
    <div className="ticket">
      <div className="head"><div className="t"><div className="no">PRINTED {when(exam.printed_at).toUpperCase()}</div><h3>{exam.name}</h3></div>
        {again ? <Pill cls="p-bad">Count again</Pill> : <Pill cls="p-fold">To count</Pill>}</div>
      {again && <div className="banner bad" style={{ margin: 0 }}><b>Your first count didn&apos;t match.</b> Nothing was saved. Fold and count all the copies again carefully, then enter the new count.
        If it still doesn&apos;t match, the owner will decide the right number.</div>}
      <form className="grid2" onSubmit={async (e) => {
        e.preventDefault();
        const form = e.currentTarget, f = new FormData(form);
        let result: { matched?: boolean; disputed?: boolean } | null = null;
        const ok = await run(async () => {
          try {
            result = await api("receipts", { body: { exam: exam.id, qty: Number(f.get("qty")), serial_from: f.get("from") ? Number(f.get("from")) : null, serial_to: f.get("to") ? Number(f.get("to")) : null, classes: exam.level ? undefined : splitBody(split) } });
          } catch (err) {
            if (err instanceof ApiError && err.status === 400 && (err.fields.qty || "").startsWith("Your count doesn")) { setAgain(true); form.reset(); result = { matched: false }; return; }
            throw err;
          }
        });
        if (!ok) return;
        const r = result as { matched?: boolean; disputed?: boolean } | null;
        if (r?.disputed) { toast("Still doesn't match. Saved and sent to the owner to decide. You can't issue this exam until then."); onDone(); }
        else if (r?.matched === false) toast("Count doesn't match. Count again.");
        else { toast("Count confirmed"); onDone(); }
      }}>
        <label>Copies folded and counted<input name="qty" type="number" min={0} inputMode="numeric" required placeholder="Count them yourself" /></label>
        {exam.numbered && <>
          <label>Lowest serial number<input name="from" type="number" min={0} inputMode="numeric" required placeholder="e.g. 1" /></label>
          <label>Highest serial number<input name="to" type="number" min={0} inputMode="numeric" required placeholder="e.g. 98" /></label>
        </>}
        {!exam.level && <div className="span2"><ClassSplit value={split} onChange={setSplit} totalName="qty" /></div>}
        <label>&nbsp;<button disabled={busy}><T>Confirm count</T></button></label>
      </form>
    </div>
  );
}


