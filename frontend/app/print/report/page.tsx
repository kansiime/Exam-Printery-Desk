"use client";
import { Shell } from "@/components/Shell";
import { PeriodSummary } from "@/components/PeriodSummary";
import { PrinterReportDownload } from "@/components/SalesReport";

export default function PrinterReportPage() {
  return <Shell allow={["printer"]}>{() => (
    <>
      <PeriodSummary title="What I printed in a period" />
      <section className="panel"><h3>My full printing report</h3>
        <p className="mini" style={{ margin: 0 }}>A PDF of every job you printed: copier meter before and after, copies, extra pages, spoilt sheets, other copier work, paper used and any gaps in the meter.</p>
        <PrinterReportDownload />
      </section>
    </>
  )}</Shell>;
}
