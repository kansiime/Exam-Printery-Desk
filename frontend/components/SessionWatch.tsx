"use client";
// Sessions like the AWS console: a countdown warning before the session ends ("Stay signed in"),
// tabs kept in step, and a clear "your session ended" sign-in when it does.
import { usePathname, useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { useSession } from "@/lib/session";

type Status = { now: string; ends_at: string; ends_because: "idle" | "max"; idle_minutes: number; max_hours: number } | { ended: true };

const WARN_MS = 2 * 60 * 1000;      // show the warning 2 minutes before the end
const CHECK_MS = 60 * 1000;         // re-check time left every minute
const PING_MS = 2 * 60 * 1000;      // while someone is using the app, tell the server every 2 minutes at most
const CHANNEL = "printery-session";

export const ENDED_KEY = "printery-session-ended";

function mmss(ms: number) {
  const s = Math.max(0, Math.ceil(ms / 1000));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

export function SessionWatch() {
  const { t } = useT();
  const { setMe } = useSession();
  const router = useRouter();
  const path = usePathname();
  const [status, setStatus] = useState<Status | null>(null);
  const [offset, setOffset] = useState(0); // server clock − this phone's clock
  const [now, setNow] = useState(() => Date.now());
  const [dismissedMax, setDismissedMax] = useState(false);
  const lastActivity = useRef(Date.now());
  const lastPing = useRef(Date.now());
  const channel = useRef<BroadcastChannel | null>(null);
  const leaving = useRef(false);

  const leave = useCallback((message: string, tell = true) => {
    if (leaving.current) return;
    leaving.current = true;
    try { sessionStorage.setItem(ENDED_KEY, JSON.stringify({ message, next: path })); } catch {}
    if (tell) channel.current?.postMessage({ type: "ended", message });
    setMe(null);
    router.replace("/login");
  }, [path, router, setMe]);

  const apply = useCallback((s: Status, share = false) => {
    if ("ended" in s) return leave(t("Your session has ended. Sign in again."));
    setOffset(new Date(s.now).getTime() - Date.now());
    setStatus(s);
    if (share) channel.current?.postMessage({ type: "status", status: s });
  }, [leave, t]);

  const check = useCallback(() => api<Status>("auth/session", { passive: true }).then((s) => apply(s)).catch(() => undefined), [apply]);
  const stay = useCallback(() => api<Status>("auth/session/keep-alive", { body: {} }).then((s) => { lastPing.current = Date.now(); apply(s, true); }).catch(() => undefined), [apply]);

  useEffect(() => {
    try { channel.current = new BroadcastChannel(CHANNEL); } catch { channel.current = null; }
    const onMsg = (e: MessageEvent) => {
      if (e.data?.type === "status") apply(e.data.status);
      if (e.data?.type === "ended") leave(e.data.message, false);
      if (e.data?.type === "signed-out") { leaving.current = true; setMe(null); router.replace("/login"); }
    };
    channel.current?.addEventListener("message", onMsg);
    const onEnded = (e: Event) => leave((e as CustomEvent).detail || t("Your session has ended. Sign in again."));
    window.addEventListener("printery:session-ended", onEnded);
    const mark = () => { lastActivity.current = Date.now(); };
    const events = ["pointerdown", "keydown", "touchstart", "scroll"] as const;
    events.forEach((ev) => window.addEventListener(ev, mark, { passive: true }));
    const vis = () => { if (document.visibilityState === "visible") check(); };
    document.addEventListener("visibilitychange", vis);
    check();
    const poll = setInterval(check, CHECK_MS);
    const tick = setInterval(() => {
      setNow(Date.now());
      // Someone is using the app: count it as activity (at most every 2 minutes).
      if (lastActivity.current > lastPing.current && Date.now() - lastPing.current > PING_MS) stay();
    }, 1000);
    return () => {
      channel.current?.removeEventListener("message", onMsg);
      channel.current?.close();
      window.removeEventListener("printery:session-ended", onEnded);
      events.forEach((ev) => window.removeEventListener(ev, mark));
      document.removeEventListener("visibilitychange", vis);
      clearInterval(poll);
      clearInterval(tick);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  if (!status || "ended" in status) return null;
  const left = new Date(status.ends_at).getTime() - (now + offset);
  if (left <= 0) { check(); return null; }
  if (left > WARN_MS) return null;
  const isMax = status.ends_because === "max";
  if (isMax && dismissedMax) return null;

  return (
    <div className="guide-backdrop" role="alertdialog" aria-modal="true" aria-labelledby="session-warn">
      <div className="guide session-warn">
        <div className="countdown" aria-live="polite">{mmss(left)}</div>
        <h2 id="session-warn">{isMax ? t("Your session is about to reach its time limit") : t("Are you still there?")}</h2>
        <p className="sub" style={{ margin: 0 }}>
          {isMax
            ? t(`For safety, sessions last at most ${status.max_hours} hours. Save what you are doing; you'll need to sign in again.`)
            : t(`You'll be signed out because of no activity for ${status.idle_minutes} minutes. Anything not saved will be lost.`)}
        </p>
        <div className="row">
          <button type="button" className="ghost" onClick={async () => {
            channel.current?.postMessage({ type: "signed-out" });
            await api("auth/logout", { body: {} }).catch(() => undefined);
            leaving.current = true;
            setMe(null);
            router.replace("/login");
          }}>{t("Sign out")}</button>
          <span className="grow" />
          {isMax
            ? <button type="button" onClick={() => setDismissedMax(true)}>{t("OK")}</button>
            : <button type="button" onClick={stay}>{t("Stay signed in")}</button>}
        </div>
      </div>
    </div>
  );
}

/** Sign out here and in this browser's other tabs. */
export function broadcastSignedOut() {
  try { const c = new BroadcastChannel(CHANNEL); c.postMessage({ type: "signed-out" }); c.close(); } catch {}
}
