"use client";
import { useState } from "react";
import { Shell } from "@/components/Shell";
import { Disclosure, EmptyCard, ErrorNote, Kpi, PageHead, Pill, useAction } from "@/components/ui";
import { api, setBranch } from "@/lib/api";
import { fmt, ugx } from "@/lib/format";
import { Me, useData, useSession } from "@/lib/session";

type Branch = {
  id: number; name: string; location: string; phone: string; is_active: boolean; created_at: string;
  managers: { id: number; name: string }[]; staff: Record<"manager" | "printer" | "store" | "sales", number>;
  kpis: { sold: number; collected: number; debt: number; cash_not_with_owner: number };
  serious: number; warnings: number; exams: number;
};

export default function BranchesPage() {
  return <Shell allow={["owner"]} exact>{(me) => <Branches me={me} />}</Shell>;
}

function Branches({ me }: { me: Me }) {
  const list = useData<Branch[]>("branches");
  const { refresh } = useSession();
  const { busy, run } = useAction();
  const rows = list.data ?? [];
  const saved = async () => { list.reload(); await refresh(); };
  const total = (k: keyof Branch["kpis"]) => rows.reduce((s, b) => s + (b.kpis[k] ?? 0), 0);

  return (
    <>
      <ErrorNote error={list.error} />
      <PageHead title="Branches" sub="Each branch runs its own printing, store, sales, cash and debts, and its people see only their own branch. Give every branch a manager on Team: they run it and get its alerts. You see every branch, and urgent warnings from all of them." />

      <Disclosure title="Add a branch" sub={rows.length ? "A new printery location" : "Your first branch takes in everything recorded so far, and all your workers"} icon="plus" primary defaultOpen={!rows.length}>
        <form onSubmit={async (e) => {
          e.preventDefault();
          const form = e.currentTarget, f = new FormData(form);
          const ok = await run(() => api("branches", { body: { name: f.get("name"), location: f.get("location"), phone: f.get("phone") } }),
            "Branch added. Now add its manager on Team.");
          if (ok) { form.reset(); await saved(); }
        }}>
          <div className="grid2">
            <label>Branch name<input name="name" required placeholder="e.g. Mbarara" /></label>
            <label>Where it is<input name="location" placeholder="e.g. High Street, Mbarara" /></label>
            <label>Phone<input name="phone" type="tel" inputMode="tel" placeholder="07…" /></label>
          </div>
          <div><button disabled={busy}>Add branch</button></div>
        </form>
      </Disclosure>

      {rows.length > 1 && (
        <div className="kpis">
          <Kpi label="Copies sold, all branches" value={fmt(total("sold"))} />
          <Kpi label="Money collected" value={<>{fmt(total("collected"))}<span className="u">UGX</span></>} />
          <Kpi label="Schools owe" value={<>{fmt(total("debt"))}<span className="u">UGX</span></>} />
          <Kpi label="Cash not yet with you" value={<>{fmt(total("cash_not_with_owner"))}<span className="u">UGX</span></>} />
        </div>
      )}

      {rows.length ? (
        <section className="branchgrid">
          {rows.map((b) => <BranchCard key={b.id} b={b} me={me} onSaved={saved} />)}
        </section>
      ) : <EmptyCard icon="grid">No branches yet. Until you add one, everything works as a single printery.</EmptyCard>}
    </>
  );
}

function BranchCard({ b, onSaved }: { b: Branch; me: Me; onSaved: () => void }) {
  const [edit, setEdit] = useState(false);
  const { busy, run } = useAction();
  const people = b.staff.printer + b.staff.store + b.staff.sales;
  return (
    <div className="ticket">
      <div className="head">
        <div className="t">
          <h3>{b.name}</h3>
          <p className="sub">{[b.location, b.phone].filter(Boolean).join(" · ") || "No address yet"}</p>
        </div>
        {!b.is_active ? <Pill cls="p-done">Closed</Pill> : b.serious ? <Pill cls="p-bad">{b.serious} warning{b.serious > 1 ? "s" : ""}</Pill> : <Pill cls="p-ready">OK</Pill>}
      </div>
      <p className="mini" style={{ margin: 0 }}>
        Manager: {b.managers.length ? <b>{b.managers.map((m) => m.name).join(", ")}</b> : <span style={{ color: "var(--bad)" }}>none yet (its alerts come to you)</span>}
        <br />{people} worker{people === 1 ? "" : "s"}: {b.staff.printer} printer, {b.staff.store} store, {b.staff.sales} sales
      </p>
      <dl className="kv">
        <dt>Print orders</dt><dd>{b.exams}</dd>
        <dt>Copies sold</dt><dd>{b.kpis.sold.toLocaleString("en-US")}</dd>
        <dt>Collected</dt><dd>{ugx(b.kpis.collected)}</dd>
        <dt>Schools owe</dt><dd>{ugx(b.kpis.debt)}</dd>
        <dt>Cash not with you</dt><dd>{ugx(b.kpis.cash_not_with_owner)}</dd>
      </dl>
      <div className="row">
        <button type="button" disabled={!b.is_active} onClick={() => { setBranch(String(b.id)); window.location.href = "/owner"; }}>Open this branch</button>
        <button type="button" className="ghost" onClick={() => { setBranch(String(b.id)); window.location.href = "/owner/team"; }}>Its team</button>
        <span className="grow" />
        <button type="button" className="ghost" onClick={() => setEdit((x) => !x)}>{edit ? "Close" : "Edit"}</button>
      </div>
      {edit && (
        <form onSubmit={async (e) => {
          e.preventDefault();
          const f = new FormData(e.currentTarget);
          const body = { name: f.get("name"), location: f.get("location"), phone: f.get("phone"), is_active: f.get("active") === "1" };
          if (await run(() => api(`branches/${b.id}`, { method: "PATCH", body }), "Saved")) { setEdit(false); onSaved(); }
        }}>
          <div className="grid2">
            <label>Branch name<input name="name" required defaultValue={b.name} /></label>
            <label>Where it is<input name="location" defaultValue={b.location} /></label>
            <label>Phone<input name="phone" type="tel" defaultValue={b.phone} /></label>
            <label>Branch<select name="active" defaultValue={b.is_active ? "1" : "0"}><option value="1">Open</option><option value="0">Closed: its people can't sign in</option></select></label>
          </div>
          <div><button disabled={busy}>Save changes</button></div>
        </form>
      )}
    </div>
  );
}
