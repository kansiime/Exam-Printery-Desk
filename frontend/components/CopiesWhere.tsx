"use client";
import { useMemo, useState } from "react";
import Link from "next/link";
import { fmt } from "@/lib/format";
import { useData } from "@/lib/session";
import { rank, split } from "@/components/StockMoves";

type Summary = { exams: { id: number; name: string; in_store: number | null; closed?: boolean }[]; sales: { id: number; name: string; holding: Record<string, number> }[] };
type Row = { key: string; group: string; cls: string; store: number; held: Record<number, number>; total: number };

/** Owner/manager dashboard: for each class, the copies in the store, with each sales person, and the total. */
export function CopiesWhere() {
  const { data } = useData<Summary>("summary/store");
  const [pick, setPick] = useState<string | null>(null);
  const { rows, groups, people } = useMemo(() => {
    const map = new Map<string, Row>();
    const people = (data?.sales ?? []).filter((s) => Object.values(s.holding).some((q) => q > 0));
    for (const e of data?.exams ?? []) {
      if (e.closed) continue;
      const { group, cls } = split(e.name);
      const key = `${group}\u0000${cls}`;
      const r = map.get(key) ?? { key, group, cls, store: 0, held: {}, total: 0 };
      r.store += e.in_store ?? 0;
      for (const s of people) r.held[s.id] = (r.held[s.id] ?? 0) + (s.holding[String(e.id)] ?? 0);
      map.set(key, r);
    }
    const rows = [...map.values()].map((r) => ({ ...r, total: r.store + Object.values(r.held).reduce((t, q) => t + q, 0) })).filter((r) => r.total > 0);
    const groups = [...new Set(rows.map((r) => r.group))];
    return { rows, groups, people };
  }, [data]);
  if (!data) return null;
  const group = pick ?? groups[0] ?? "";
  const shown = rows.filter((r) => group === "*" || r.group === group);
  const many = people.length > 4; // more than 4 sales people: one "With sales people" column
  const withSales = (r: Row) => Object.values(r.held).reduce((t, q) => t + q, 0);
  const sum = (f: (r: Row) => number, rs = shown) => rs.reduce((t, r) => t + f(r), 0);
  const byGroup = groups.filter((g) => group === "*" || g === group).map((g) => [g, shown.filter((r) => r.group === g).sort((a, b) => rank(a.cls) - rank(b.cls))] as const);
  const cols = 3 + (many ? 1 : people.length);

  return (
    <section className="panel stockmoves copieswhere">
      <div className="row" style={{ alignItems: "flex-end", flexWrap: "wrap", gap: 12 }}>
        <div className="grow"><h3 style={{ margin: 0 }}>Where the copies are</h3>
          <p className="mini" style={{ margin: "4px 0 0" }}>All term exams: <b>{fmt(sum((r) => r.store, rows))}</b> in the store · <b>{fmt(sum(withSales, rows))}</b> with sales people · <b>{fmt(sum((r) => r.total, rows))}</b> in total</p></div>
        {groups.length > 0 && <label style={{ margin: 0, minWidth: 220 }}>Term exam<select value={group} onChange={(e) => setPick(e.target.value)}>
          {groups.map((g) => <option key={g} value={g}>{g}</option>)}<option value="*">All term exams</option>
        </select></label>}
      </div>
      {!rows.length ? <p className="mini" style={{ margin: 0 }}>No copies in the store or with sales people right now.</p> : (
        <div className="tablewrap"><table className="movetable">
          <thead><tr>
            <th>Class</th><th className="n">In store</th>
            {many ? <th className="n hide-sm">With sales people</th> : people.map((p) => <th key={p.id} className="n hide-sm">With {p.name.split(" ")[0]}</th>)}
            <th className="n show-sm-cell">With sales</th><th className="n">Total</th>
          </tr></thead>
          <tbody>
            {byGroup.map(([g, rs]) => [
              ...(group === "*" ? [<tr key={"g" + g} className="grp"><td colSpan={cols + 1}>{g}</td></tr>] : []),
              ...rs.map((r) => (
                <tr key={r.key}>
                  <td><b>{r.cls}</b></td>
                  <td className="n">{fmt(r.store)}</td>
                  {many ? <td className="n hide-sm">{fmt(withSales(r))}</td> : people.map((p) => <td key={p.id} className={`n hide-sm ${r.held[p.id] ? "" : "muted"}`}>{fmt(r.held[p.id] ?? 0)}</td>)}
                  <td className="n show-sm-cell">{fmt(withSales(r))}</td>
                  <td className="n"><b>{fmt(r.total)}</b></td>
                </tr>
              )),
            ])}
          </tbody>
          <tfoot><tr>
            <td>Total</td><td className="n">{fmt(sum((r) => r.store))}</td>
            {many ? <td className="n hide-sm">{fmt(sum(withSales))}</td> : people.map((p) => <td key={p.id} className="n hide-sm">{fmt(sum((r) => r.held[p.id] ?? 0))}</td>)}
            <td className="n show-sm-cell">{fmt(sum(withSales))}</td><td className="n">{fmt(sum((r) => r.total))}</td>
          </tr></tfoot>
        </table></div>
      )}
      <div className="mini"><Link href="/owner/reports">Stock reports and downloads →</Link></div>
    </section>
  );
}
