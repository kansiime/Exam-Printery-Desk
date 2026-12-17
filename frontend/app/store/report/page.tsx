"use client";
import { Shell } from "@/components/Shell";
import { PeriodSummary } from "@/components/PeriodSummary";
import { MyReports } from "@/components/ReportLibrary";
import { DailySheet } from "@/components/DailySheet";

export default function StoreReportPage() {
  return <Shell allow={["store"]}>{() => (
    <>
      <MyReports role="store" />
      <DailySheet />
      <PeriodSummary title="What I counted, issued and took back in a period" />
    </>
  )}</Shell>;
}
