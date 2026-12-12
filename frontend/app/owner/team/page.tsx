"use client";
import { useState } from "react";
import { WorkerDevices } from "@/components/Devices";
import { Shell } from "@/components/Shell";
import { Disclosure, EmptyCard, ErrorNote, GiveResetCode, PageHead, Pill, useAction } from "@/components/ui";
import { api } from "@/lib/api";
import { ROLE_LABEL, when } from "@/lib/format";
import { BranchRef, Me, chosenBranch, isAdmin, useData } from "@/lib/session";

type User = {
  id: number; username: string; first_name: string; last_name: string; name: string; role: string; phone: string; email: string; is_active: boolean;
  commission_percent: string; locked_until: string | null; branch: number | null; branch_name: string; last_sign_in: string | null;
};

export default function TeamPage() {
  return <Shell allow={["owner"]}>{(me) => <Team me={me} />}</Shell>;
}

/** The super admin makes anyone; a branch manager makes the workers of their own branch. */
const jobsFor = (me: Me) => (isAdmin(me) ? ["sales", "printer", "store", "manager", "owner"] : ["sales", "printer", "store"]);

const roleSelect = (me: Me, value?: string) => (
  <select name="role" defaultValue={value ?? "sales"}>
    {jobsFor(me).map((r) => <option key={r} value={r}>{ROLE_LABEL[r]}</option>)}
  </select>
);

/** Super admin only: the branch a person works in (the super admin role ignores it). */
const branchSelect = (branches: BranchRef[], value?: number | null) => (
  <select name="branch" defaultValue={value ? String(value) : ""} required>
    <option value="" disabled>Choose…</option>
    {branches.filter((b) => b.is_active !== false || b.id === value).map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
  </select>
);

function Team({ me }: { me: Me }) {
  const users = useData<User[]>("users");
  const { busy, run } = useAction();
  const team = (users.data ?? []).filter((u) => u.id !== me.id);
  const admin = isAdmin(me);
  const here = chosenBranch(me);
  const askBranch = admin && me.branches.length > 0;
  const groups = new Map<string, User[]>();
  for (const u of team) {
    const g = u.role === "owner" ? "Super admins" : u.branch_name || "No branch";
    groups.set(g, [...(groups.get(g) ?? []), u]);
  }
  return (
    <>
      <ErrorNote error={users.error} />
      <PageHead title="Team" sub={admin
        ? "Each person gets their own login and sees only their own branch and the screens for their job. Give each branch a manager; managers add their own workers. Switch an account off to stop someone; their records stay."
        : `Your workers at ${me.branch?.name ?? "your branch"}. Each gets their own login and sees only the screens for their job. Switch an account off to stop someone; their records stay.`} />

      <Disclosure title={admin ? "Add a person" : "Add a worker"} sub={admin ? "Create a login for a branch manager, printer, store keeper or sales person" : "Create a login for a printer, store keeper or sales person"} icon="plus" primary defaultOpen={!team.length}>
        <form onSubmit={async (e) => {
          e.preventDefault();
          const form = e.currentTarget, f = new FormData(form);
          const body: Record<string, unknown> = { username: f.get("username"), first_name: f.get("first_name"), last_name: f.get("last_name"), phone: f.get("phone"), email: f.get("email") || "", role: f.get("role"), password: f.get("password") };
          if (askBranch && f.get("role") !== "owner") body.branch = Number(f.get("branch"));
          const ok = await run(() => api("users", { body }), "Account created. Give them the username and password.");
          if (ok) { form.reset(); users.reload(); }
        }}>
          <div className="grid2">
            <label>First name<input name="first_name" required /></label>
            <label>Last name<input name="last_name" /></label>
            <label>Job<span>{roleSelect(me)}</span></label>
            {askBranch && <label>Branch<span>{branchSelect(me.branches, here?.id)}</span></label>}
            <label>Phone<input name="phone" type="tel" inputMode="tel" placeholder="07…" /></label>
            <label>Email (optional, for weekly reports)<input name="email" type="email" inputMode="email" placeholder="name@example.com" /></label>
            <label>Username<input name="username" required autoCapitalize="none" placeholder="e.g. musa" /></label>
            <label>Starting password<input name="password" required minLength={8} placeholder="8+ characters" /></label>
          </div>
          <div><button disabled={busy}>Create account</button></div>
        </form>
      </Disclosure>

      {team.length ? [...groups.entries()].map(([group, people]) => (
        <section className="block" key={group}>
          <div className="sectiontitle"><h2>{groups.size > 1 || admin ? group : "Your team"}</h2><span className="count">{people.length}</span></div>
          {people.map((u) => <Member key={u.id} me={me} user={u} onSaved={users.reload} />)}
        </section>
      )) : <EmptyCard icon="users">No workers yet. Use “Add a worker” above.</EmptyCard>}
    </>
  );
}

function Member({ me, user: u, onSaved }: { me: Me; user: User; onSaved: () => void }) {
  const [edit, setEdit] = useState(false);
  const { busy, run } = useAction();
  const initials = (u.first_name[0] ?? u.username[0] ?? "?") + (u.last_name[0] ?? "");
  const admin = isAdmin(me);
  // Managers and super admins are changed only by the super admin.
  const editable = admin || !["owner", "manager"].includes(u.role);
  return (
    <div className="ticket">
      <div className="head" style={{ alignItems: "center" }}>
        <span className="avatar" aria-hidden="true">{initials.toUpperCase()}</span>
        <div className="t"><h3>{u.name}</h3><p className="sub">{ROLE_LABEL[u.role]}{u.branch_name ? ` at ${u.branch_name}` : ""} · username <b>{u.username}</b>{u.phone ? ` · ${u.phone}` : ""}{u.email ? ` · ${u.email}` : ""}{Number(u.commission_percent) ? ` · ${Number(u.commission_percent)}% commission` : ""}<br />
          <span className="mini">{u.last_sign_in ? `Last signed in ${when(u.last_sign_in)}` : "Has never signed in"} · <a href={`/owner/history?person=${u.id}`}>See what they did</a></span></p></div>
        {!u.is_active && <Pill cls="p-done">Switched off</Pill>}
        {u.locked_until && new Date(u.locked_until) > new Date() && <>
          <Pill cls="p-bad">Locked</Pill>
          <button type="button" className="ghost" disabled={busy} onClick={() => run(() => api(`users/${u.id}/unlock`, { body: {} }), "Account unlocked").then(onSaved)}>Unlock</button>
        </>}
        {editable && <button type="button" className="ghost" onClick={() => setEdit((x) => !x)}>{edit ? "Close" : "Edit"}</button>}
      </div>
      {edit && <WorkerDevices userId={u.id} />}
      {edit && <GiveResetCode userId={u.id} label="Create a password reset code" />}
      {edit && (
        <form onSubmit={async (e) => {
          e.preventDefault();
          const f = new FormData(e.currentTarget);
          const body: Record<string, unknown> = { first_name: f.get("first_name"), last_name: f.get("last_name"), phone: f.get("phone"), email: f.get("email") || "", role: f.get("role"), is_active: f.get("active") === "1", commission_percent: f.get("commission") || 0 };
          if (f.get("branch")) body.branch = Number(f.get("branch"));
          if (f.get("password")) body.password = f.get("password");
          if (await run(() => api(`users/${u.id}`, { method: "PATCH", body }), "Saved")) { setEdit(false); onSaved(); }
        }}>
          <div className="grid2">
            <label>First name<input name="first_name" defaultValue={u.first_name} /></label>
            <label>Last name<input name="last_name" defaultValue={u.last_name} /></label>
            <label>Job<span>{roleSelect(me, u.role)}</span></label>
            {admin && me.branches.length > 0 && u.role !== "owner" && <label>Branch<span>{branchSelect(me.branches, u.branch)}</span></label>}
            <label>Phone<input name="phone" type="tel" defaultValue={u.phone} /></label>
            <label>Email (for weekly reports)<input name="email" type="email" defaultValue={u.email} placeholder="name@example.com" /></label>
            <label>Account<select name="active" defaultValue={u.is_active ? "1" : "0"}><option value="1">Active</option><option value="0">Switched off</option></select></label>
            <label>New password (optional)<input name="password" minLength={8} placeholder="Leave empty to keep" /></label>
            <label>Commission on money collected (%)<input name="commission" type="number" min={0} max={100} step="0.5" inputMode="decimal" defaultValue={Number(u.commission_percent) || ""} placeholder="e.g. 10 (sales people)" /></label>
          </div>
          <div><button disabled={busy}>Save changes</button></div>
        </form>
      )}
    </div>
  );
}
