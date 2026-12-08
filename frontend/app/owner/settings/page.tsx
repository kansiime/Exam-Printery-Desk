"use client";
import Link from "next/link";
import { useState } from "react";
import { Shell } from "@/components/Shell";
import { ErrorNote, PageHead, useAction } from "@/components/ui";
import { api } from "@/lib/api";
import { when } from "@/lib/format";
import { type Me, isAdmin, useData } from "@/lib/session";

type Prices = { bot_lower: number | null; bot_upper: number | null; mot_lower: number | null; mot_upper: number | null;
  eot_lower: number | null; eot_upper: number | null; other_price: number | null };
type Row = Prices & { branch: number | null; branch_name: string; updated_at: string; updated_by: string; missing: string[] };

const KINDS: [string, string][] = [["bot", "Beginning of Term (BOT)"], ["mot", "Mid of Term (MOT)"], ["eot", "End of Term (EOT)"],
  ["oth", "Other exams by class (mocks, tests)"]];

export default function SettingsPage() {
  return <Shell allow={["owner"]}>{(me) => <Settings me={me} />}</Shell>;
}

function Settings({ me }: { me: Me }) {
  const data = useData<Row[]>("settings");
  const rows = data.data ?? [];
  return (
    <>
      <ErrorNote error={data.error} />
      <PageHead title="Settings" sub={isAdmin(me) && rows.length > 1
        ? "Each branch's prices. Choose a branch at the top of the screen to see only that one."
        : "Your branch's prices per copy. Orders then only ask how many copies to print."} />
      {rows.map((r) => <PriceCard key={r.branch ?? 0} r={r} showBranch={isAdmin(me)} onSaved={data.reload} />)}
    </>
  );
}

function PriceCard({ r, showBranch, onSaved }: { r: Row; showBranch: boolean; onSaved: () => void }) {
  const { busy, run } = useAction();
  const [p, setP] = useState<Prices>(r);
  const set = (k: keyof Prices, v: string) => setP({ ...p, [k]: v === "" ? null : Number(v) });
  const input = (k: keyof Prices, label: string) => (
    <label>{label}<input type="number" min={1} inputMode="numeric" value={p[k] ?? ""} placeholder="Not set" onChange={(e) => set(k, e.target.value)} /></label>
  );
  return (
    <section className="block">
      <div className="sectiontitle"><h2>Prices per copy{showBranch && r.branch_name ? `: ${r.branch_name}` : ""}</h2></div>
      {!!r.missing.length && <div className="banner info">Some prices are not set yet. Orders for those exams can&apos;t be placed until they are.</div>}
      <form onSubmit={async (e) => {
        e.preventDefault();
        if (await run(() => api("settings", { method: "PATCH", body: { branch: r.branch, ...p } }), "Prices saved")) onSaved();
      }}>
        <div className="classgrid"><table>
          <thead><tr><th>Term exam</th><th>Baby class to P.3 (UGX)</th><th>P.4 to P.7 (UGX)</th></tr></thead>
          <tbody>{KINDS.map(([k, label]) => (
            <tr key={k}><td><b>{label}</b></td>
              <td><input aria-label={`${label} Baby class to P.3`} type="number" min={1} inputMode="numeric" value={p[`${k}_lower` as keyof Prices] ?? ""} placeholder="Not set" onChange={(e) => set(`${k}_lower` as keyof Prices, e.target.value)} /></td>
              <td><input aria-label={`${label} P.4 to P.7`} type="number" min={1} inputMode="numeric" value={p[`${k}_upper` as keyof Prices] ?? ""} placeholder="Not set" onChange={(e) => set(`${k}_upper` as keyof Prices, e.target.value)} /></td>
            </tr>
          ))}</tbody>
        </table></div>
        <div className="grid3">{input("other_price", "Exams not for a class, e.g. S.4 mocks (UGX)")}</div>
        <div><button disabled={busy}>Save prices</button></div>
        <p className="mini" style={{ margin: 0 }}>
          New orders use these prices. A term exam already running keeps its own prices; change one on <Link href="/owner/series">Term exams</Link> → Prices.
          Sales already made keep the price they were sold at.{r.updated_by ? ` Last changed by ${r.updated_by}, ${when(r.updated_at)}.` : ""}
        </p>
      </form>
    </section>
  );
}

