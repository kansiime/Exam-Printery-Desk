"use client";
import { useState } from "react";
import Link from "next/link";
import { Pill, T, useAction, useToast } from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import { fmt, when } from "@/lib/format";
import { useData } from "@/lib/session";
import { ClassSplit, type Split, splitBody } from "@/components/ClassSplit";

export type StoreExam = { id: number; name: string; level: string; numbered: boolean; counted: number | null; issued: number | null; returned: number | null; in_store: number | null;
  final_count?: boolean; to_count: boolean; printed_at: string | null; disputed?: boolean; count_again?: boolean };
export type StoreSummary = { printing: { exam: string; started_at: string; printer: string }[]; exams: StoreExam[]; sales: { id: number; name: string; cash_held: number; holding: Record<string, number> }[] };
export type Move = { id: number; exam_name: string; sales_name: string; qty: number; serials: string; created_at: string; by?: string; by_role?: string; handed_at?: string | null; handed_by_name?: string; counted_at?: string | null; exam?: number; accepted_at?: string | null; sales_count?: number | null; disputed?: boolean; count_tries?: number };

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
