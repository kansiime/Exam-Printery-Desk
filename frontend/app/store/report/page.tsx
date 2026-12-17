"use client";
import { Shell } from "@/components/Shell";
import { PeriodSummary } from "@/components/PeriodSummary";
import { StoreReportDownload } from "@/components/SalesReport";

export default function StoreReportPage() {
  return <Shell allow={["store"]}>{() => (
    <>
      <PeriodSummary title="What I counted, issued and took back in a period" />
      <section className="panel"><h3>My full store report</h3>
        <p className="mini" style={{ margin: 0 }}>A PDF of the copies you counted, issued and took back, whether each sales person&apos;s count matched, and the cash you received and handed to the manager.</p>
        <StoreReportDownload />
      </section>
    </>
  )}</Shell>;
}
