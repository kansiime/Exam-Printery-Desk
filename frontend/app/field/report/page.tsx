"use client";
import { Shell } from "@/components/Shell";
import { PeriodSummary } from "@/components/PeriodSummary";
import { SalesReportDownload } from "@/components/SalesReport";

export default function SalesReportPage() {
  return <Shell allow={["sales"]}>{() => (
    <>
      <PeriodSummary title="What I received and sold in a period" />
      <section className="panel"><h3>My full sales report</h3>
        <p className="mini" style={{ margin: 0 }}>A PDF of what you received from the store, sold to each school, collected, handed in, and what schools still owe you.</p>
        <SalesReportDownload />
      </section>
    </>
  )}</Shell>;
}
