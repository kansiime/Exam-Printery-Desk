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
type Row = Prices & { branch: number | null; branch_name: string; updated_at: string; updated_by: string; missing: string[]; copiers: string[] };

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
      {rows.map((r) => <div key={r.branch ?? 0}>
        <PriceCard r={r} showBranch={isAdmin(me)} onSaved={data.reload} />
        <CopierCard r={r} showBranch={isAdmin(me)} onSaved={data.reload} />
      </div>)}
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
        if (await run(() => api("settings", { method: "PATCH", body: { branch: r.branch, ...pricesOnly(p) } }), "Prices saved")) onSaved();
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


const PRICE_KEYS = ["bot_lower", "bot_upper", "mot_lower", "mot_upper", "eot_lower", "eot_upper", "oth_lower", "oth_upper", "other_price"];
const pricesOnly = (p: Prices) => Object.fromEntries(PRICE_KEYS.map((k) => [k, p[k as keyof Prices] ?? null]));

function CopierCard({ r, showBranch, onSaved }: { r: Row; showBranch: boolean; onSaved: () => void }) {
  const { busy, run } = useAction();
  const [names, setNames] = useState<string[]>(r.copiers?.length ? r.copiers : ["Main copier"]);
  const [add, setAdd] = useState("");
  const save = (list: string[]) => run(() => api("settings", { method: "PATCH", body: { branch: r.branch, copiers: list } }), "Copiers saved")
    .then((ok) => { if (ok) { setNames(list); onSaved(); } });
  return (
    <section className="block">
      <div className="sectiontitle"><h2>Copiers{showBranch && r.branch_name ? `: ${r.branch_name}` : ""}</h2></div>
      <p className="mini" style={{ marginTop: 0 }}>
        Printers pick their copier from this list when they start a job. A copier runs one job at a time: while one printer
        is printing on it, the others must use another copier or wait until the count is posted, so meter readings never overlap.
      </p>
      <div className="classgrid"><table>
        <thead><tr><th>Copier</th><th></th></tr></thead>
        <tbody>{names.map((n) => (
          <tr key={n}><td><b>{n}</b></td>
            <td style={{ textAlign: "right" }}>{names.length > 1 &&
              <button type="button" className="ghost" disabled={busy} onClick={() => save(names.filter((x) => x !== n))}>Remove</button>}</td></tr>
        ))}</tbody>
      </table></div>
      <form onSubmit={async (e) => {
        e.preventDefault();
        const v = add.trim().replace(/\s+/g, " ");
        if (!v) return;
        await save([...names, v]);
        setAdd("");
      }}>
        <div className="grid2">
          <label>Add a copier<input value={add} onChange={(e) => setAdd(e.target.value)} placeholder="e.g. Copier 2 (Kyocera)" maxLength={60} /></label>
        </div>
        <div><button disabled={busy || !add.trim()}>Add copier</button></div>
      </form>
    </section>
  );
}
