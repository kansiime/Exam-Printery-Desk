"use client";
// The start-up screen: a small printer printing a page, the business name, and messages that
// change while the app loads (a sleeping server can take up to a minute to wake up).
import { useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { Logo } from "./icons";

const STEPS: [number, string][] = [
  [0, "Preparing your desk…"],
  [4, "Waking up the server…"],
  [12, "Still waking up. This can take up to a minute on the first visit."],
  [40, "Almost there…"],
];

export function Splash() {
  const { t } = useT();
  const [business, setBusiness] = useState("Exam Printery Desk");
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    try { const me = JSON.parse(localStorage.getItem("printery-me") || "null"); if (me?.business) setBusiness(me.business); } catch {}
    const tick = setInterval(() => setSeconds((s) => s + 1), 1000);
    return () => clearInterval(tick);
  }, []);
  const message = [...STEPS].reverse().find(([at]) => seconds >= at)![1];
  return (
    <div className="splash" role="status" aria-live="polite" aria-label={t("Loading")}>
      <div className="printer-art" aria-hidden="true">
        <div className="paper-in" />
        <div className="printer-body"><div className="slot" /><div className="light" /></div>
        <div className="paper-out"><span /><span /><span /><span className="short" /></div>
      </div>
      <div className="splash-brand"><span className="logo"><Logo size={20} /></span><b>{business}</b></div>
      <p className="splash-msg">{t(message)}</p>
      <div className="splash-bar" aria-hidden="true"><span /></div>
    </div>
  );
}
