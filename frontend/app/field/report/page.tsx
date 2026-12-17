"use client";
import { Shell } from "@/components/Shell";
import { PeriodSummary } from "@/components/PeriodSummary";
import { MyReports } from "@/components/ReportLibrary";

export default function SalesReportPage() {
  return <Shell allow={["sales"]}>{() => (
    <>
      <MyReports role="sales" />
      <PeriodSummary title="What I received and sold in a period" />
    </>
  )}</Shell>;
}
