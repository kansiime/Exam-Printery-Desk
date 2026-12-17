"use client";
import { Shell } from "@/components/Shell";
import { PeriodSummary } from "@/components/PeriodSummary";
import { MyReports } from "@/components/ReportLibrary";

export default function StoreReportPage() {
  return <Shell allow={["store"]}>{() => (
    <>
      <MyReports role="store" />
      <PeriodSummary title="What I counted, issued and took back in a period" />
    </>
  )}</Shell>;
}
