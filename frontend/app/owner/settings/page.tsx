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
type Row = Prices & { branch: number | null; branch_name: string; updated_at: string; updated_by: string; missing: string[]; copiers: string[]; smart: Limit[] };
type Limit = { key: string; label: string; value: number; default: number; min: number; max: number; step: number; group: string };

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
        <SmartLimitsCard r={r} showBranch={isAdmin(me)} onSaved={data.reload} />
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

const GROUPS: [string, string][] = [["general", "Scores"], ["sales", "Sales"], ["cash", "Cash"], ["store", "Store, printing and expenses"], ["debts", "Debt prediction"]];

function SmartLimitsCard({ r, showBranch, onSaved }: { r: Row; showBranch: boolean; onSaved: () => void }) {
  const { busy, run } = useAction();
  const [v, setV] = useState<Record<string, string>>(() => Object.fromEntries(r.smart.map((x) => [x.key, String(x.value)])));
  const changed = r.smart.filter((x) => x.value !== x.default).length;
  const save = (body: Record<string, string>) =>
    run(() => api("settings", { method: "PATCH", body: { branch: r.branch, smart: body } }), "Smart checks limits saved").then((ok) => { if (ok) onSaved(); return ok; });
  return (
    <section className="block">
      <div className="sectiontitle"><h2>Smart checks limits{showBranch && r.branch_name ? `: ${r.branch_name}` : ""}</h2></div>
      <p className="mini" style={{ marginTop: 0 }}>
        When <Link href="/owner/smart">Smart checks</Link> flags an entry or raises a score. Lower numbers flag more; higher numbers flag less.
        Leave a box empty to use the default. {changed ? `${changed} changed from the default.` : "All at the default."}
      </p>
      <form onSubmit={async (e) => { e.preventDefault(); await save(v); }}>
        {GROUPS.map(([g, title]) => {
          const items = r.smart.filter((x) => x.group === g);
          return !!items.length && (
            <fieldset key={g} className="limits">
              <legend>{title}</legend>
              <div className="grid2">{items.map((x) => (
                <label key={x.key}>{x.label}
                  <input type="number" inputMode="decimal" min={x.min} max={x.max} step={x.step} value={v[x.key] ?? ""} placeholder={`Default ${x.default}`}
                    onChange={(e) => setV({ ...v, [x.key]: e.target.value })} />
                  <span className="mini">Default {x.default} · {x.min} to {x.max}</span>
                </label>
              ))}</div>
            </fieldset>
          );
        })}
        <div className="row-actions">
          <button disabled={busy}>Save limits</button>
          {!!changed && <button type="button" className="ghost" disabled={busy} onClick={async () => {
            if (await save({})) setV(Object.fromEntries(r.smart.map((x) => [x.key, String(x.default)])));
          }}>Reset all to defaults</button>}
        </div>
      </form>
    </section>
  );
}
