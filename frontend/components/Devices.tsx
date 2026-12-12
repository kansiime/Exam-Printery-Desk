"use client";
// Signed-in devices, like the AWS console's sessions: where you are signed in, and sign out any of them.
import { api } from "@/lib/api";
import { when } from "@/lib/format";
import { useT } from "@/lib/i18n";
import { useData } from "@/lib/session";
import { Pill, useAction } from "./ui";

type Device = { id: number; device: string; ip: string | null; signed_in: string; last_active: string; expires_at: string; this_device: boolean };
type Data = { active: Device[]; recent: { device: string; ip: string | null; ended_at: string; why: string }[]; idle_minutes: number; max_hours: number };

export function MyDevices() {
  const { t } = useT();
  const d = useData<Data>("auth/sessions");
  const { busy, run } = useAction();
  const others = (d.data?.active ?? []).filter((x) => !x.this_device).length;
  return (
    <section className="panel">
      <div><h2>{t("Signed-in devices")}</h2>
        <p className="sub">Where your account is signed in now. You're signed out after {d.data?.idle_minutes ?? 60} minutes with no activity, and after {d.data?.max_hours ?? 12} hours in any case. If you see a device you don&apos;t know, sign it out and change your password.</p></div>
      <ul className="feed">
        {(d.data?.active ?? []).map((x) => (
          <li key={x.id}>
            <span className="grow"><b>{x.device}</b> {x.this_device && <Pill cls="p-ready">{t("This device")}</Pill>}
              <br /><span className="mini">Signed in {when(x.signed_in)} · last active {when(x.last_active)}{x.ip ? ` · ${x.ip}` : ""}</span></span>
            {!x.this_device && <span className="act"><button type="button" className="danger" disabled={busy}
              onClick={() => run(() => api(`auth/sessions/${x.id}/end`, { body: {} }), "Device signed out").then(d.reload)}>{t("Sign out")}</button></span>}
          </li>
        ))}
      </ul>
      {others > 0 && <div><button type="button" className="ghost" disabled={busy}
        onClick={() => run(() => api("auth/sessions/end-others", { body: {} }), "Signed out everywhere else").then(d.reload)}>{t("Sign out all other devices")}</button></div>}
      {!!d.data?.recent.length && <>
        <h3>{t("Recently ended")}</h3>
        <ul className="feed">{d.data.recent.map((r, i) => (
          <li key={i}><time>{when(r.ended_at)}</time><span className="grow">{r.device}{r.ip ? ` · ${r.ip}` : ""} · <span className="mini">{r.why}</span></span></li>
        ))}</ul>
      </>}
    </section>
  );
}

/** For the owner or manager on Team: a worker's devices and "Sign out everywhere". */
export function WorkerDevices({ userId }: { userId: number }) {
  const { t } = useT();
  const d = useData<Device[]>(`users/${userId}/sessions`);
  const { busy, run } = useAction();
  const list = d.data ?? [];
  return (
    <div className="row" style={{ alignItems: "flex-start" }}>
      <span className="mini grow">{list.length ? `${t("Signed in on")} ${list.map((x) => `${x.device} (last active ${when(x.last_active)})`).join("; ")}` : t("Not signed in on any device.")}</span>
      {!!list.length && <button type="button" className="danger" disabled={busy}
        onClick={() => run(() => api(`users/${userId}/sessions`, { body: {} }), "Signed out everywhere").then(d.reload)}>{t("Sign out everywhere")}</button>}
    </div>
  );
}
