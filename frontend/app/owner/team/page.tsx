"use client";
import { useEffect, useMemo, useState } from "react";
import { WorkerDevices } from "@/components/Devices";
import { Shell } from "@/components/Shell";
import { Disclosure, EmptyCard, ErrorNote, GiveResetCode, PageHead, useAction } from "@/components/ui";
import { Icon } from "@/components/icons";
import { api } from "@/lib/api";
import { ROLE_LABEL, when } from "@/lib/format";
import { BranchRef, Me, chosenBranch, isAdmin, useData } from "@/lib/session";

type User = {
  id: number; username: string; first_name: string; last_name: string; name: string; role: string; phone: string; email: string; is_active: boolean;
  commission_percent: string; locked_until: string | null; branch: number | null; branch_name: string; last_sign_in: string | null;
  last_active: string | null; devices: number;
};

export default function TeamPage() {
  return <Shell allow={["owner"]}>{(me) => <Team me={me} />}</Shell>;
}

/** The super admin makes anyone; a branch manager makes the workers of their own branch. */
const jobsFor = (me: Me) => (isAdmin(me) ? ["sales", "store", "manager", "owner"] : ["sales", "store"]);

const roleSelect = (me: Me, value?: string) => (
  <select name="role" defaultValue={value ?? "sales"}>
    {[...jobsFor(me), ...(value && !jobsFor(me).includes(value) ? [value] : [])].map((r) => <option key={r} value={r}>{ROLE_LABEL[r]}</option>)}
  </select>
);

/** Super admin only: the branch a person works in (the super admin role ignores it). */
const branchSelect = (branches: BranchRef[], value?: number | null) => (
  <select name="branch" defaultValue={value ? String(value) : ""} required>
    <option value="" disabled>Choose…</option>
    {branches.filter((b) => b.is_active !== false || b.id === value).map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
  </select>
);

/** How the business flows: the order of the lanes in each branch. */
const LANES: { role: string; title: string; icon: string; job: string }[] = [
  { role: "printer", title: "Printing", icon: "printer", job: "Prints the exams and posts the copier meter" },
  { role: "store", title: "Store", icon: "box", job: "Folds, counts, issues copies and keeps the cash" },
  { role: "sales", title: "Sales", icon: "route", job: "Sells to schools and collects the money" },
];
/** Printers are not added as workers for now: the Printing lane shows only for printer accounts made before. */
const lanesFor = (users: User[]) => LANES.filter((l) => l.role !== "printer" || users.some((u) => u.role === "printer"));
const ONLINE_MS = 5 * 60 * 1000;

const waPhone = (p: string) => { const d = p.replace(/\D/g, ""); return d.startsWith("0") && d.length === 10 ? "256" + d.slice(1) : d; };
const locked = (u: User) => !!u.locked_until && new Date(u.locked_until) > new Date();
const initialsOf = (u: User) => ((u.first_name[0] ?? u.username[0] ?? "?") + (u.last_name[0] ?? "")).toUpperCase();

function ago(iso: string) {
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 90) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  if (s < 7 * 86400) return `${Math.round(s / 86400)} days ago`;
  return when(iso);
}

type State = "online" | "signed" | "away" | "never" | "off" | "locked";
function stateOf(u: User): [State, string] {
  if (!u.is_active) return ["off", "Switched off"];
  if (locked(u)) return ["locked", "Locked after wrong passwords"];
  if (u.last_active && Date.now() - new Date(u.last_active).getTime() < ONLINE_MS) return ["online", "Online now"];
  if (u.devices > 0 && u.last_active) return ["signed", `Signed in · active ${ago(u.last_active)}`];
  if (u.last_sign_in) return ["away", `Last signed in ${ago(u.last_sign_in)}`];
  return ["never", "Has never signed in"];
}

function Team({ me }: { me: Me }) {
  const users = useData<User[]>("users");
  const { busy, run } = useAction();
  const [q, setQ] = useState("");
  const [showOff, setShowOff] = useState(false);
  const [open, setOpen] = useState<number | null>(null);
  const all = (users.data ?? []).filter((u) => u.id !== me.id);
  const admin = isAdmin(me);
  const here = chosenBranch(me);
  const askBranch = admin && me.branches.length > 0;
  const off = all.filter((u) => !u.is_active).length;
  const team = all.filter((u) => (showOff || u.is_active) && (!q.trim() || `${u.name} ${u.username} ${u.phone}`.toLowerCase().includes(q.trim().toLowerCase())));
  const online = all.filter((u) => stateOf(u)[0] === "online").length;
  const admins = team.filter((u) => u.role === "owner");
  const branches = useMemo(() => {
    const m = new Map<string, User[]>();
    for (const u of team.filter((x) => x.role !== "owner")) m.set(u.branch_name || "No branch", [...(m.get(u.branch_name || "No branch") ?? []), u]);
    return [...m.entries()];
  }, [team]);
  const chosen = all.find((u) => u.id === open) ?? null;
  const count = (r: string) => all.filter((u) => u.role === r && u.is_active).length;

  return (
    <>
      <ErrorNote error={users.error} />
      <PageHead title="Team" sub={admin
        ? "Everyone who works in the business, laid out the way exams move: the store, then sales. Tap a person to call, see what they did or change their account."
        : `Your workers at ${me.branch?.name ?? "your branch"}, laid out the way exams move. Tap a person to call, see what they did or change their account.`} />

      <div className="team-strip">
        <div className="team-stat live"><span className="dot" />{online} online now</div>
        {admin && <div className="team-stat"><Icon name="star" size={16} />{count("manager")} manager{count("manager") === 1 ? "" : "s"}</div>}
        {lanesFor(all).map((l) => <div className="team-stat" key={l.role}><Icon name={l.icon} size={16} />{count(l.role)} {l.title.toLowerCase()}</div>)}
        <label className="team-search"><Icon name="search" size={16} /><input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find by name, username or phone" aria-label="Find a person" /></label>
        {!!off && <label className="team-off"><input type="checkbox" checked={showOff} onChange={(e) => setShowOff(e.target.checked)} /> Show {off} switched off</label>}
      </div>

      <Disclosure title={admin ? "Add a person" : "Add a worker"} sub={admin ? "Create a login for a branch manager, store keeper or sales person" : "Create a login for a store keeper or sales person"} icon="plus" primary key={users.data ? "ready" : "loading"} defaultOpen={!!users.data && !all.length}>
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

      {!!users.data && !all.length && <EmptyCard icon="users">No workers yet. Use “Add a worker” above.</EmptyCard>}
      {!!all.length && !team.length && <EmptyCard icon="search">Nobody matches “{q}”.</EmptyCard>}

      {!!admins.length && (
        <section className="org-branch org-top">
          <header><div><span className="org-kicker">Runs the whole business</span><h2>Super admins</h2></div></header>
          <div className="org-leads">{admins.map((u) => <Person key={u.id} u={u} lead onOpen={setOpen} />)}</div>
        </section>
      )}

      {branches.map(([name, people]) => {
        const leads = people.filter((u) => u.role === "manager");
        const live = people.filter((u) => stateOf(u)[0] === "online").length;
        return (
          <section className="org-branch" key={name}>
            <header>
              <div><span className="org-kicker">Branch</span><h2>{name}</h2></div>
              <div className="org-meta">{people.length} {people.length === 1 ? "person" : "people"}{live ? <> · <span className="live-text"><span className="dot" />{live} online</span></> : null}</div>
            </header>
            {(admin || leads.length > 0) && (
              <div className="org-leads">
                {leads.length ? leads.map((u) => <Person key={u.id} u={u} lead onOpen={setOpen} />)
                  : <div className="org-empty">No branch manager yet. The super admin gets this branch’s alerts.</div>}
              </div>
            )}
            <div className="org-flow">
              {lanesFor(all).map((l, i) => {
                const lane = people.filter((u) => u.role === l.role);
                return (
                  <div className="org-lane" key={l.role} data-step={i + 1}>
                    <div className="lane-head">
                      <span className={`lane-icon r-${l.role}`}><Icon name={l.icon} size={18} /></span>
                      <div><h3>{l.title} <span className="count">{lane.length}</span></h3><p className="mini">{l.job}</p></div>
                    </div>
                    <div className="lane-people">
                      {lane.length ? lane.map((u) => <Person key={u.id} u={u} onOpen={setOpen} />) : <div className="org-empty">Nobody yet</div>}
                    </div>
                  </div>
                );
              })}
            </div>
          </section>
        );
      })}

      {chosen && <PersonSheet me={me} user={chosen} onClose={() => setOpen(null)} onSaved={users.reload} />}
    </>
  );
}

function Person({ u, lead, onOpen }: { u: User; lead?: boolean; onOpen: (id: number) => void }) {
  const [state, text] = stateOf(u);
  return (
    <button type="button" className={`person ${lead ? "lead" : ""} s-${state}`} onClick={() => onOpen(u.id)} aria-label={`${u.name}, ${ROLE_LABEL[u.role]}, ${text}`}>
      <span className={`pav r-${u.role}`}>{initialsOf(u)}<i className="sdot" /></span>
      <span className="pbody">
        <b>{u.name}</b>
        <span className="mini">{lead ? ROLE_LABEL[u.role] + " · " : ""}@{u.username}{u.phone ? ` · ${u.phone}` : ""}</span>
        <span className={`pstate s-${state}`}>{text}</span>
      </span>
    </button>
  );
}

function PersonSheet({ me, user: u, onClose, onSaved }: { me: Me; user: User; onClose: () => void; onSaved: () => void }) {
  const [edit, setEdit] = useState(false);
  const { busy, run } = useAction();
  const admin = isAdmin(me);
  // Managers and super admins are changed only by the super admin.
  const editable = admin || !["owner", "manager"].includes(u.role);
  const [state, text] = stateOf(u);
  useEffect(() => {
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [onClose]);
  return (
    <div className="guide-backdrop" role="dialog" aria-modal="true" aria-labelledby="person-name" onClick={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="guide person-sheet">
        <div className="ps-head">
          <span className={`pav big r-${u.role} s-${state}`}>{initialsOf(u)}<i className="sdot" /></span>
          <div className="grow">
            <h2 id="person-name">{u.name}</h2>
            <p className="mini">{ROLE_LABEL[u.role]}{u.branch_name ? ` at ${u.branch_name}` : ""} · @{u.username}</p>
            <span className={`pstate s-${state}`}>{text}{u.devices > 1 ? ` · ${u.devices} devices` : ""}</span>
          </div>
          <button type="button" className="ghost" onClick={onClose} aria-label="Close">✕</button>
        </div>
        <div className="ps-actions">
          {u.phone && <a className="ghostlink" href={`tel:${u.phone}`}><Icon name="phone" size={16} /> Call</a>}
          {u.phone && <a className="ghostlink" href={`https://wa.me/${waPhone(u.phone)}`} target="_blank" rel="noopener"><Icon name="chat" size={16} /> WhatsApp</a>}
          <a className="ghostlink" href={`/owner/history?person=${u.id}`}><Icon name="clock" size={16} /> See what they did</a>
          {locked(u) && <button type="button" className="ghost" disabled={busy} onClick={() => run(() => api(`users/${u.id}/unlock`, { body: {} }), "Account unlocked").then(onSaved)}>Unlock</button>}
        </div>
        <dl className="ps-facts">
          <div><dt>Phone</dt><dd>{u.phone || "–"}</dd></div>
          <div><dt>Email</dt><dd>{u.email || "–"}</dd></div>
          <div><dt>Last signed in</dt><dd>{u.last_sign_in ? when(u.last_sign_in) : "Never"}</dd></div>
          {u.role === "sales" && <div><dt>Commission</dt><dd>{Number(u.commission_percent) ? `${Number(u.commission_percent)}%` : "None"}</dd></div>}
        </dl>
        {editable && !edit && <div><button type="button" onClick={() => setEdit(true)}>Change account</button></div>}
        {edit && <>
          <WorkerDevices userId={u.id} />
          <GiveResetCode userId={u.id} label="Create a password reset code" />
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
            <div className="row-actions"><button disabled={busy}>Save changes</button><button type="button" className="ghost" onClick={() => setEdit(false)}>Cancel</button></div>
          </form>
        </>}
      </div>
    </div>
  );
}
