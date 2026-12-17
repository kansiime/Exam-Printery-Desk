"use client";
import { useState } from "react";
import { T, useAction } from "@/components/ui";
import { api } from "@/lib/api";
import { fmt } from "@/lib/format";
import { useData } from "@/lib/session";
import { ClassSplit, type Split, splitBody } from "@/components/ClassSplit";

export type IssueExam = { id: number; name: string; level: string; in_store: number | null; final_count?: boolean; disputed?: boolean };
export type IssueSales = { id: number; name: string };

/** Give copies to a sales person. The store keeper hands them over; the owner or a manager distributes them and the
 *  sales person collects them at the store. Either way the sales person counts them there, blind. */
export function IssueForm({ exams, sales, onDone, title = "2. Issue copies to a sales person", boss = false }: {
  exams: IssueExam[]; sales: IssueSales[]; onDone: () => void; title?: string; boss?: boolean;
}) {
  const { busy, run } = useAction();
  const [examId, setExamId] = useState<number | null>(null);
  const [split, setSplit] = useState<Split>({});
  const exam = exams.find((e) => e.id === examId) ?? exams[0];
  return (
    <section className="panel">{title && <h3>{title}</h3>}
      {boss && <p className="mini" style={{ margin: 0 }}>The store keeper is told to hand the copies over and taps “Handed over” when the sales person collects them. The sales person then counts them at the store; they become theirs only when the count matches.</p>}
      <form onSubmit={async (e) => {
        e.preventDefault();
        const form = e.currentTarget, f = new FormData(form);
        const who = sales.find((s) => s.id === Number(f.get("sales")))?.name ?? "The sales person";
        const ok = await run(() => api("issues", { body: { exam: Number(f.get("exam")), sales: Number(f.get("sales")), qty: Number(f.get("qty")), classes: exam?.level ? undefined : splitBody(split) } }),
          boss ? `Copies given. ${who} collects them at the store and counts them there.` : "Copies issued");
        if (ok) { form.reset(); setSplit({}); onDone(); }
      }}>
        <label>Exam<select name="exam" required value={exam?.id ?? ""} onChange={(e) => { setExamId(Number(e.target.value)); setSplit({}); }}>{exams.map((e) => <option key={e.id} value={e.id}>{e.name}{e.final_count ? "" : ` (${fmt(e.in_store)} in store)`}</option>)}</select></label>
        <label>Sales person<select name="sales" required>{sales.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select></label>
        <label>Copies<input name="qty" type="number" min={1} inputMode="numeric" required /></label>
        {exam && !exam.level && <ClassSplit value={split} onChange={setSplit} totalName="qty" />}
        <div><button disabled={busy || !exams.length || !sales.length}><T>{boss ? "Give copies" : "Issue copies"}</T></button></div>
      </form>
      {!exams.length && <p className="mini" style={{ margin: 0 }}>No copies in the store yet. The store keeper must count printed copies first.</p>}
    </section>
  );
}

/** Owner/manager: give copies to sales people from what is in the store. */
export function DistributeCopies({ onDone }: { onDone?: () => void }) {
  const sum = useData<{ exams: IssueExam[]; sales: IssueSales[] }>("summary/store");
  const exams = (sum.data?.exams ?? []).filter((e) => !e.disputed && !e.final_count && (e.in_store ?? 0) > 0);
  return <IssueForm boss title="" exams={exams} sales={sum.data?.sales ?? []} onDone={() => { sum.reload(); onDone?.(); }} />;
}
