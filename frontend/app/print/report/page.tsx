"use client";
import { Shell } from "@/components/Shell";
import { PeriodSummary } from "@/components/PeriodSummary";
import { MyReports } from "@/components/ReportLibrary";
import { DailySheet } from "@/components/DailySheet";

export default function PrinterReportPage() {
  return <Shell allow={["printer"]}>{() => (
    <>
      <MyReports role="printer" />
      <DailySheet />
      <PeriodSummary title="What I printed in a period" />
    </>
  )}</Shell>;
}
