"use client";
import { useMemo, useState } from "react";
import { T, useAction } from "@/components/ui";
import { api } from "@/lib/api";
import { fmt } from "@/lib/format";
import { useData } from "@/lib/session";

export type MoveExam = { id: number; name: string; numbered?: boolean; in_store: number | null; final_count?: boolean; disputed?: boolean; closed?: boolean };
export type MoveSales = { id: number; name: string; holding: Record<string, number> };

const ORDER = ["P.7", "P.6", "P.5", "P.4", "P.3", "P.2", "P.1", "Top", "Middle", "Baby"];
export const rank = (c: string) => { const i = ORDER.findIndex((o) => c.toLowerCase().startsWith(o.toLowerCase())); return i < 0 ? 99 : i; };

/** "EOT Term 1 2026 · P.7" → group "EOT Term 1 2026", class "P.7". */
export function split(name: string) {
  const i = name.lastIndexOf(" · ");
  return i < 0 ? { group: name, cls: "Copies" } : { group: name.slice(0, i), cls: name.slice(i + 3) };
}

type Row = { exam: MoveExam; group: string; cls: string; avail: number; holds: number };

function grouped(rows: Row[]) {
  const map = new Map<string, Row[]>();
  for (const r of rows) map.set(r.group, [...(map.get(r.group) ?? []), r]);
  return [...map.entries()].map(([g, rs]) => [g, rs.sort((a, b) => rank(a.cls) - rank(b.cls))] as const);
}

/** Issue or take back several classes at once, as a table. The store keeper gets both tabs; the owner and managers
 *  give copies (the store keeper then hands them over). */
export function StockMoves({ exams, sales, onDone, boss = false }: { exams: MoveExam[]; sales: MoveSales[]; onDone: () => void; boss?: boolean }) {
  const [tab, setTab] = useState<"issue" | "return">("issue");
  const [who, setWho] = useState<number | null>(null);
  const person = sales.find((s) => s.id === who) ?? sales[0];
  const first = person?.name.split(" ")[0] ?? "They";
  const issueRows: Row[] = exams.filter((e) => !e.disputed && !e.closed && !e.final_count && (e.in_store ?? 0) > 0)
    .map((e) => ({ exam: e, ...split(e.name), avail: e.in_store ?? 0, holds: person?.holding[String(e.id)] ?? 0 }));
  const returnRows: Row[] = person ? Object.entries(person.holding).filter(([, q]) => q > 0).map(([id, q]) => {
    const e = exams.find((x) => x.id === Number(id)) ?? { id: Number(id), name: "Exam", in_store: null };
    return { exam: e, ...split(e.name), avail: q, holds: q };
  }) : [];
  return (
    <section className="panel stockmoves">
      {!boss && (
        <div className="seg" role="tablist">
          <button type="button" role="tab" aria-selected={tab === "issue"} className={tab === "issue" ? "on" : ""} onClick={() => setTab("issue")}>Issue copies</button>
          <button type="button" role="tab" aria-selected={tab === "return"} className={tab === "return" ? "on" : ""} onClick={() => setTab("return")}>Receive returns</button>
        </div>
      )}
      <div className="toprow">
        <label>Sales person<select value={person?.id ?? ""} onChange={(e) => setWho(Number(e.target.value))}>{sales.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select></label>
        <span className="mini">{tab === "issue"
          ? boss ? `Type how many copies of each class to give. Leave a class empty to skip it. The store keeper hands them over; ${first} then counts them at the store.`
                 : `Type how many copies of each class to give. Leave a class empty to skip it. ${first} then counts them blind.`
          : `Only classes ${first} holds are listed. Count what ${first} hands back; ${first} then enters their own count.`}</span>
      </div>
      {person && <MoveTable key={`${tab}-${person.id}`} kind={tab} rows={tab === "issue" ? issueRows : returnRows} person={person} boss={boss} onDone={onDone} />}
      {!sales.length && <p className="mini" style={{ margin: 0 }}>No sales people yet.</p>}
    </section>
  );
}

function MoveTable({ kind, rows, person, boss, onDone }: { kind: "issue" | "return"; rows: Row[]; person: MoveSales; boss: boolean; onDone: () => void }) {
  const { busy, run } = useAction();
  const [qty, setQty] = useState<Record<number, string>>({});
  const [serials, setSerials] = useState<Record<number, string>>({});
  const first = person.name.split(" ")[0];
  const groups = useMemo(() => grouped(rows), [rows]);
  const n = (id: number) => Math.max(0, Math.floor(Number(qty[id] || 0)));
  const picked = rows.filter((r) => n(r.exam.id) > 0);
  const total = picked.reduce((t, r) => t + n(r.exam.id), 0);
  const over = rows.find((r) => n(r.exam.id) > r.avail);
  const issue = kind === "issue";
  if (!rows.length) return <p className="mini" style={{ margin: 0 }}>{issue ? "No copies in the store yet. Printed copies appear here once the store keeper has counted them." : `${person.name} holds no copies right now.`}</p>;
  const sum = (f: (r: Row) => number) => rows.reduce((t, r) => t + f(r), 0);
  return (
    <form onSubmit={async (e) => {
      e.preventDefault();
      const body = { sales: person.id, rows: picked.map((r) => ({ exam: r.exam.id, qty: n(r.exam.id), serials: serials[r.exam.id] || "" })) };
      const ok = await run(() => api(issue ? "issues/bulk" : "returns/bulk", { body }),
        issue ? (boss ? `${fmt(total)} copies given. The store keeper hands them over; ${first} counts them at the store.` : `${fmt(total)} copies issued. ${first} now counts them.`)
              : `${fmt(total)} copies recorded back. ${first} now enters their own count; they are back in stock when the counts match.`);
      if (ok) { setQty({}); setSerials({}); onDone(); }
    }}>
      <div className="tablewrap"><table className="movetable">
        <thead><tr>
          <th>Class</th>
          {issue ? <><th className="n">In store</th><th className="n hide-sm">{first} holds</th></> : <th className="n">{first} holds</th>}
          <th className="n"><span className="hide-sm">{issue ? "Copies to give" : "Copies returned"}</span><span className="show-sm">{issue ? "Give" : "Back"}</span></th>
          <th className="n hide-sm">{issue ? "Left in store" : `${first} keeps`}</th>
        </tr></thead>
        <tbody>
          {groups.map(([g, rs]) => [
            <tr key={"g" + g} className="grp"><td colSpan={5}>{g}</td></tr>,
            ...rs.map((r) => {
              const v = n(r.exam.id), bad = v > r.avail;
              return (
                <tr key={r.exam.id} className={v ? "filled" : ""}>
                  <td><b>{r.cls}</b>{r.exam.numbered && v > 0 && <input className="serials" placeholder="Serials e.g. 001-040" value={serials[r.exam.id] ?? ""} onChange={(e) => setSerials({ ...serials, [r.exam.id]: e.target.value })} required aria-label={`Serial numbers for ${r.cls}`} />}</td>
                  <td className="n">{fmt(r.avail)}</td>
                  {issue && <td className="n hide-sm">{fmt(r.holds)}</td>}
                  <td className="n"><input type="number" min={0} inputMode="numeric" placeholder="0" value={qty[r.exam.id] ?? ""} className={bad ? "bad" : ""}
                    aria-label={`${issue ? "Copies to give" : "Copies returned"}: ${r.group} ${r.cls}`} onChange={(e) => setQty({ ...qty, [r.exam.id]: e.target.value })} /></td>
                  <td className={`n hide-sm ${bad ? "bad" : "muted"}`}>{fmt(r.avail - v)}</td>
                </tr>
              );
            }),
          ])}
        </tbody>
        <tfoot><tr>
          <td>Total</td><td className="n">{fmt(sum((r) => r.avail))}</td>
          {issue && <td className="n hide-sm">{fmt(sum((r) => r.holds))}</td>}
          <td className="n">{fmt(total)}</td><td className="n hide-sm">{fmt(sum((r) => r.avail) - total)}</td>
        </tr></tfoot>
      </table></div>
      <div className="movefoot">
        <span className={`mini ${over ? "badtext" : ""}`}>{over
          ? `${over.cls}: only ${fmt(over.avail)} ${issue ? "copies are in the store" : `copies are with ${first}`}.`
          : picked.length ? `${picked.length} class${picked.length > 1 ? "es" : ""} · ${fmt(total)} copies ${issue ? `to ${person.name}` : `back from ${person.name}`}` : "Type a number in at least one class."}</span>
        <button disabled={busy || !total || !!over}><T>{issue ? (boss ? `Give ${fmt(total)} copies` : `Issue ${fmt(total)} copies`) : `Receive ${fmt(total)} copies`}</T></button>
      </div>
    </form>
  );
}

/** Owner/manager: give copies to sales people from what is in the store. */
export function DistributeCopies({ onDone }: { onDone?: () => void }) {
  const sum = useData<{ exams: MoveExam[]; sales: MoveSales[] }>("summary/store");
  return <StockMoves boss exams={sum.data?.exams ?? []} sales={sum.data?.sales ?? []} onDone={() => { sum.reload(); onDone?.(); }} />;
}
