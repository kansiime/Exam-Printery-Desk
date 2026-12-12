"use client";
import Link from "next/link";
import { Pill, useAction } from "@/components/ui";
import { api } from "@/lib/api";
import { fmt, ugx, when } from "@/lib/format";
import { useT } from "@/lib/i18n";

export type Reason = { text: string; points: number };
export type Risk = { user_id: number; name: string; role: string; score: number; level: "high" | "watch" | "low"; last_week: number | null; reasons: Reason[]; summary: string };
export type Unusual = { key: string; at: string; kind: string; who: string; text: string; usual: string; times: number | null; level: "bad" | "warn"; link: string };
export type DebtGuess = { school_id: number; school: string; phone: string; owes: number; days: number; chance: number; level: "good" | "warn" | "bad"; why: string[]; action: string; sellers: string };
export type Smart = {
  risk: Risk[]; unusual: Unusual[]; debts: DebtGuess[];
  totals: { owed: number; likely: number; doubtful: number; unusual_week: number; high_risk: number };
  data_days: number;
};

const LEVEL: Record<string, [string, string]> = {
  high: ["p-bad", "High risk"], watch: ["p-fold", "Watch"], low: ["p-ready", "Low risk"],
  bad: ["p-bad", "Unlikely"], warn: ["p-fold", "Maybe"], good: ["p-ready", "Likely"],
};

export function RiskList({ rows }: { rows: Risk[] }) {
  const { t } = useT();
  if (!rows.length) return <div className="panel"><p className="empty">{t("No sales people with records yet.")}</p></div>;
  return (
    <section className="block">
      <p className="sub">{t("Each person is compared with their own past weeks and with the rest of the team. 0 is normal, 100 is very unusual.")}</p>
      <div className="risk-grid">
        {rows.map((r) => {
          const diff = r.last_week == null ? null : r.score - r.last_week;
          return (
            <div className={`panel risk risk-${r.level}`} key={r.user_id}>
              <div className="risk-head">
                <div className="score" aria-label={`${t("Risk score")} ${r.score}`}><b>{r.score}</b><span>/100</span></div>
                <div className="grow">
                  <h3>{r.name}</h3>
                  <p className="mini">{t(r.role)} · {r.summary}</p>
                </div>
                <Pill cls={LEVEL[r.level][0]}>{t(LEVEL[r.level][1])}</Pill>
              </div>
              <div className="bar"><i style={{ width: `${r.score}%` }} /></div>
              {diff != null && <p className="mini">{diff === 0 ? t("Same as last week") : <>{diff > 0 ? "▲" : "▼"} {Math.abs(diff)} {t("since last week")}</>}</p>}
              {r.reasons.length ? (
                <ul className="why">{r.reasons.map((x, i) => <li key={i}><span className="pts">+{x.points}</span>{x.text}</li>)}</ul>
              ) : <p className="mini">{t("Nothing unusual in the last 30 days.")}</p>}
            </div>
          );
        })}
      </div>
    </section>
  );
}

export function UnusualList({ rows, onDone }: { rows: Unusual[]; onDone: () => void }) {
  const { t } = useT();
  const { busy, run } = useAction();
  if (!rows.length) return <div className="panel"><p className="empty">{t("Nothing unusual found in the last 30 days.")}</p></div>;
  return (
    <section className="block">
      <p className="sub">{t("Entries far from what is normal for that person, school, exam or copier. Mark one as fine and it won't show again.")}</p>
      <ul className="unusual">
        {rows.map((u) => (
          <li key={u.key} className={u.level}>
            <div className="u-top">
              {u.times != null && <span className="times">{u.times}×</span>}
              <div className="grow">
                <b>{u.text}</b>
                <p className="mini">{t(u.kind)} · {u.who} · {when(u.at)} · {t("usual")}: {u.usual}</p>
              </div>
            </div>
            <div className="u-act">
              <Link className="ghostlink" href={u.link}>{t("Open")}</Link>
              <button className="ghost" disabled={busy} onClick={async () => { if (await run(() => api("smart/dismiss", { body: { key: u.key } }), t("Marked as fine"))) onDone(); }}>{t("Looks fine")}</button>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}

export function DebtList({ rows }: { rows: DebtGuess[] }) {
  const { t } = useT();
  if (!rows.length) return <div className="panel"><p className="empty">{t("No schools owe money.")}</p></div>;
  return (
    <section className="block">
      <p className="sub">{t("Chance each school pays within 30 days, from how it paid before, how old the debt is and whether it kept its promises. Chase the red ones first.")}</p>
      <ul className="debt-guess">
        {rows.map((r) => (
          <li key={r.school_id} className="panel">
            <div className="dg-top">
              <div className={`chance c-${r.level}`}><b>{r.chance}%</b><span>{t("chance")}</span></div>
              <div className="grow">
                <h3>{r.school}</h3>
                <p className="mini">{t("Owes")} <b>{ugx(r.owes)}</b> · {fmt(r.days)} {t("days")} · {r.sellers}</p>
              </div>
              <Pill cls={LEVEL[r.level][0]}>{t(LEVEL[r.level][1])}</Pill>
            </div>
            <ul className="why">{r.why.map((w, i) => <li key={i}>{w}</li>)}</ul>
            <div className="dg-act"><span className="mini">{t("Suggested")}: <b>{t(r.action)}</b></span><Link className="ghostlink" href={`/debts/${r.school_id}`}>{t("Open debt")}</Link></div>
          </li>
        ))}
      </ul>
    </section>
  );
}
