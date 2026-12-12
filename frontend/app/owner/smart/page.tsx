"use client";
import { useState } from "react";
import { Shell } from "@/components/Shell";
import { ErrorNote, Kpi, PageHead } from "@/components/ui";
import { DebtList, RiskList, UnusualList, type Smart } from "@/components/Smart";
import { fmt, ugx } from "@/lib/format";
import { useData } from "@/lib/session";
import { useT } from "@/lib/i18n";

export default function SmartPage() {
  return <Shell allow={["owner", "manager"]}>{() => <SmartChecks />}</Shell>;
}

function SmartChecks() {
  const { t } = useT();
  const s = useData<Smart>("smart");
  const [tab, setTab] = useState<"risk" | "unusual" | "debts">("risk");
  const d = s.data;
  return (
    <>
      <ErrorNote error={s.error} />
      <PageHead title="Smart checks" sub={<>The app studies your own records every day and points at what needs a look. Nothing leaves your system and no outside service is used. A score is a reason to check, not proof.</>} />
      <div className="kpis">
        <Kpi label={t("High-risk people")} value={fmt(d?.totals.high_risk)} bad={!!d?.totals.high_risk} />
        <Kpi label={t("Unusual entries (7 days)")} value={fmt(d?.totals.unusual_week)} bad={!!d?.totals.unusual_week} />
        <Kpi label={t("Debt likely to be paid")} value={ugx(d?.totals.likely)} />
        <Kpi label={t("Debt at risk")} value={ugx(d?.totals.doubtful)} bad={!!d?.totals.doubtful} />
      </div>
      <div className="seg" role="tablist">
        {([["risk", "Risk scores"], ["unusual", "Unusual entries"], ["debts", "Debt prediction"]] as const).map(([k, l]) => (
          <button key={k} role="tab" aria-selected={tab === k} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>{t(l)}</button>
        ))}
      </div>
      {d && d.data_days < 28 && <p className="banner info">{t("Still learning")}: {fmt(d.data_days)} {t("days of records so far. Scores get sharper after about 4 weeks.")}</p>}
      {tab === "risk" && <RiskList rows={d?.risk ?? []} />}
      {tab === "unusual" && <UnusualList rows={d?.unusual ?? []} onDone={s.reload} />}
      {tab === "debts" && <DebtList rows={d?.debts ?? []} />}
    </>
  );
}

