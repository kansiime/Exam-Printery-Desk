"use client";
import { MyDashboard } from "@/components/MyDashboard";
import { useState } from "react";
import { Shell } from "@/components/Shell";
import { CancelOrReport, DataTable, EmptyCard, ErrorNote, Feed, PageHead, Pill, T, useAction, useToast } from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import { fmt, when } from "@/lib/format";
import { type Me, useData } from "@/lib/session";
import { DayClosesToConfirm } from "@/components/DayClose";
import { StoreReportDownload } from "@/components/SalesReport";
import { RequestMoreCopies } from "@/components/CopyRequests";
import { ClassSplit, type Split, splitBody } from "@/components/ClassSplit";
import { IssueForm } from "@/components/IssueForm";

type StoreExam = { id: number; name: string; level: string; numbered: boolean; counted: number | null; issued: number | null; returned: number | null; in_store: number | null;
  final_count?: boolean; to_count: boolean; printed_at: string | null; disputed?: boolean; count_again?: boolean };
type Closing = { id: number; title: string; exams: { exam: number; label: string; state: "to_count" | "count_again" | "done"; counted_by: string }[] }[];
type Summary = { printing: { exam: string; started_at: string; printer: string }[]; exams: StoreExam[]; sales: { id: number; name: string; cash_held: number; holding: Record<string, number> }[] };
type Move = { id: number; exam_name: string; sales_name: string; qty: number; serials: string; created_at: string; by?: string; by_role?: string; handed_at?: string | null; handed_by_name?: string; counted_at?: string | null; exam?: number; accepted_at?: string | null; sales_count?: number | null; disputed?: boolean; count_tries?: number };
type Receipt = { id: number; exam_name: string; qty: number; serial_from: number | null; serial_to: number | null; created_at: string };

export default function StorePage() {
  return <Shell allow={["store", "owner"]}>{(me) => <Store me={me} />}</Shell>;
}

function Store({ me }: { me: Me }) {
  const sum = useData<Summary>("summary/store");
  const closing = useData<Closing>(me.role === "store" ? "leftover-counts" : null);
  const issues = useData<Move[]>("issues");
  const returns = useData<Move[]>("returns");
  const receipts = useData<Receipt[]>("receipts");
  const reload = () => { sum.reload(); issues.reload(); returns.reload(); receipts.reload(); closing.reload(); };
  const exams = sum.data?.exams ?? [];
  const sales = sum.data?.sales ?? [];
  const toCountBack = (returns.data ?? []).filter((x) => !x.counted_at && !x.accepted_at && !x.disputed);
  const toHand = (issues.data ?? []).filter((x) => x.by_role && x.by_role !== "store" && !x.accepted_at && !x.disputed);
  const moves = [
    ...(issues.data ?? []).map((x) => ({ key: "i" + x.id, at: x.created_at, text: <>{x.by_role && x.by_role !== "store" ? <>{x.by} gave</> : "Issued"} <b>{fmt(x.qty)}</b> of {x.exam_name} to {x.sales_name} {issuePill(x)}</>, act: <CancelOrReport type="issue" id={x.id} onDone={reload} /> })),
    ...(returns.data ?? []).map((x) => ({ key: "r" + x.id, at: x.created_at, text: !x.counted_at && !x.accepted_at && !x.disputed ? <>{x.sales_name} handed back copies of {x.exam_name} <Pill cls="p-fold">To count</Pill></> : <>Received <b>{fmt(x.qty)}</b> of {x.exam_name} back from {x.sales_name}{x.disputed ? <> <Pill cls="p-bad">Waiting for owner</Pill></> : !x.accepted_at ? <> <Pill cls="p-fold">{(x.count_tries ?? 0) > 0 ? "Counts differ: count again together" : `Waiting for ${x.sales_name}'s count`}</Pill></> : null}</>, act: <CancelOrReport type="return" id={x.id} onDone={reload} /> })),
    ...(receipts.data ?? []).map((x) => ({ key: "c" + x.id, at: x.created_at, text: <>Counted <b>{fmt(x.qty)}</b> of {x.exam_name}{x.serial_from != null ? ` (serials ${x.serial_from}–${x.serial_to})` : ""}</>, act: <CancelOrReport type="receipt" id={x.id} onDone={reload} /> })),
  ].sort((a, b) => b.at.localeCompare(a.at)).slice(0, 15);

  return (
    <>
      <ErrorNote error={sum.error} />
      <MyDashboard />
      <section className="block">
        <h3>1. Fold and count</h3>
        {exams.filter((e) => e.to_count).map((e) => <CountTicket key={e.id} exam={e} onDone={reload} />)}
        {!exams.some((e) => e.to_count) && <EmptyCard icon="box">Nothing waiting to count. Exams appear here when the printer taps “Post printed”.</EmptyCard>}
        {!!sum.data?.printing.length && (
          <div className="panel">
            <h3>Being printed now</h3>
            <Feed empty="" items={sum.data.printing.map((p, i) => ({ key: i, at: p.started_at, text: <><b>{p.exam}</b> · started by {p.printer}. It comes here once they post the count.</> }))} />
          </div>
        )}
      </section>
      {!!toCountBack.length && (
        <section className="block">
          <div className="sectiontitle"><h2>Copies handed back to count</h2><span className="tabcount">{toCountBack.length}</span></div>
          <p className="mini" style={{ margin: 0 }}>A sales person handed these copies back and entered their own count. Count them yourself; you won&apos;t see their number. The return is done when the counts match.</p>
          {toCountBack.map((x) => <CountBack key={x.id} x={x} exam={exams.find((e) => e.id === x.exam)} onDone={reload} />)}
        </section>
      )}
      {!!toHand.length && (
        <section className="block">
          <div className="sectiontitle"><h2>Copies to hand over</h2><span className="tabcount">{toHand.length}</span></div>
          <p className="mini" style={{ margin: 0 }}>The owner or manager gave these copies to sales people. When the sales person comes, give them the copies and tap “Handed over”. They then count the copies in front of you and enter their count on their phone.</p>
          {toHand.map((x) => (
            <div className="ticket" key={x.id}>
              <div className="head"><div className="t"><div className="no">GIVEN {when(x.created_at).toUpperCase()} BY {(x.by || "").toUpperCase()}</div><h3>{x.exam_name}</h3></div>
                <div style={{ textAlign: "right" }}><div className="big" style={{ fontSize: "1.3rem" }}>{fmt(x.qty)}</div><div className="mini">for {x.sales_name}</div></div></div>
              {!x.handed_at
                ? <HandOver x={x} onDone={reload} />
                : (x.count_tries ?? 0) > 0
                ? <div className="banner bad" style={{ margin: 0 }}><b>{x.sales_name}&apos;s count didn&apos;t match.</b> Count the copies again together, then {x.sales_name} enters the new count. If it still doesn&apos;t match, the owner decides.</div>
                : <span className="mini"><Pill cls="p-ready">Handed over</Pill> {when(x.handed_at)}{x.handed_by_name ? ` by ${x.handed_by_name}` : ""}. Waiting for {x.sales_name} to count them.</span>}
            </div>
          ))}
        </section>
      )}
      {(closing.data ?? []).map((c) => <FinalCount key={c.id} c={c} onDone={reload} />)}
      <div className="split">
        <IssueForm exams={exams.filter((e) => !e.disputed && (e.final_count || (e.in_store ?? 0) > 0))} sales={sales} onDone={reload} />
        <ReturnForm exams={exams} sales={sales} onDone={reload} />
      </div>
      <DayClosesToConfirm />
      <section className="block">
        <h3>Stock</h3>
        <DataTable<StoreExam> rows={exams.filter((e) => e.counted != null)} rowKey={(e) => e.id} empty="No stock yet."
          columns={[
            { label: "Exam", cell: (e) => <><b>{e.name}</b>{e.disputed && <> <Pill cls="p-bad">Waiting for owner</Pill></>}</> },
            { label: "Counted", cell: (e) => fmt(e.counted) },
            { label: "Issued", cell: (e) => fmt(e.issued) },
            { label: "Returned", cell: (e) => fmt(e.returned) },
            { label: "In store", cell: (e) => e.final_count ? <span className="mini">Final count: count what is there</span> : <b>{fmt(e.in_store)}</b>, bad: (e) => (e.in_store ?? 0) < 0 },
          ]} />
      </section>
      {me.role === "store" && <RequestMoreCopies who="store" />}
      {me.role === "store" && <section className="panel"><h3>My store report</h3>
        <p className="mini" style={{ margin: 0 }}>A PDF of the copies you counted, issued and took back, whether each sales person&apos;s count matched, and the cash you received and handed to the manager.</p>
        <StoreReportDownload />
      </section>}
      <section className="panel"><h3>Recent store movements</h3><Feed items={moves} empty="Counts, issues and returns appear here." /></section>
    </>
  );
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

function CountBack({ x, exam, onDone }: { x: Move; exam?: StoreExam; onDone: () => void }) {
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

function HandOver({ x, onDone }: { x: Move; onDone: () => void }) {
  const { busy, run } = useAction();
  return (
    <div className="row" style={{ gap: 10, alignItems: "center", flexWrap: "wrap" }}>
      <span className="mini grow">When {x.sales_name} comes, give them the {fmt(x.qty)} copies, then tap “Handed over”. {x.sales_name} then counts them in front of you.</span>
      <button disabled={busy} onClick={() => run(() => api(`issues/${x.id}/handover`, { body: {} }), `Handed over. ${x.sales_name} can now count them.`).then((ok) => { if (ok) onDone(); })}><T>Handed over</T></button>
    </div>
  );
}

function issuePill(x: Move) {
  if (x.accepted_at) return <Pill cls="p-ready">Counted and accepted</Pill>;
  if (x.disputed) return <Pill cls="p-bad">Waiting for owner</Pill>;
  if ((x.count_tries ?? 0) > 0) return <Pill cls="p-bad">Counts differ: count again together</Pill>;
  if (!x.handed_at) return <Pill cls="p-fold">To hand over</Pill>;
  return <Pill cls="p-fold">{`Waiting for ${x.sales_name}'s count`}</Pill>;
}

function ReturnForm({ exams, sales, onDone }: { exams: StoreExam[]; sales: Summary["sales"]; onDone: () => void }) {
  const [who, setWho] = useState<number | null>(null);
  const [examId, setExamId] = useState<number | null>(null);
  const [split, setSplit] = useState<Split>({});
  const { busy, run } = useAction();
  const person = sales.find((s) => s.id === who) ?? sales[0];
  const held = person ? Object.entries(person.holding).map(([id, q]) => ({ id: Number(id), q, name: exams.find((e) => e.id === Number(id))?.name ?? "Exam" })) : [];
  const pickedId = held.find((h) => h.id === examId)?.id ?? held[0]?.id;
  const picked = exams.find((e) => e.id === pickedId);
  return (
    <section className="panel"><h3>3. Receive returns</h3>
      <form onSubmit={async (e) => {
        e.preventDefault();
        const form = e.currentTarget, f = new FormData(form);
        const ok = await run(() => api("returns", { body: { sales: person!.id, exam: Number(f.get("exam")), qty: Number(f.get("qty")), classes: picked && !picked.level ? splitBody(split) : undefined } }), `Returns recorded. ${person!.name} now enters their own count; the copies are back in stock when the counts match.`);
        if (ok) { form.reset(); setSplit({}); onDone(); }
      }}>
        <label>Sales person<select value={person?.id ?? ""} onChange={(e) => setWho(Number(e.target.value))}>{sales.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select></label>
        <label>Exam<select name="exam" required value={pickedId ?? ""} onChange={(e) => { setExamId(Number(e.target.value)); setSplit({}); }}>{held.map((h) => <option key={h.id} value={h.id}>{h.name} (holding {fmt(h.q)})</option>)}</select></label>
        <label>Copies returned<input name="qty" type="number" min={1} inputMode="numeric" required /></label>
        {picked && !picked.level && <ClassSplit value={split} onChange={setSplit} totalName="qty" />}
        <div><button disabled={busy || !held.length}><T>Receive returns</T></button></div>
      </form>
    </section>
  );
}
