"use client";
import { Shell } from "@/components/Shell";
import { MyDashboard } from "@/components/MyDashboard";

/** Printer, store keeper and sales person: their week, what is waiting, and quick links to their work. */
export default function DashboardPage() {
  return <Shell allow={["printer", "store", "sales"]} exact>{() => <MyDashboard />}</Shell>;
}
