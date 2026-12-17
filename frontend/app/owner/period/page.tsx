"use client";
import { Shell } from "@/components/Shell";
import { PeriodSummary } from "@/components/PeriodSummary";

export default function PeriodPage() {
  return <Shell allow={["owner"]}>{() => <PeriodSummary title="Issued and sold in a period" />}</Shell>;
}
