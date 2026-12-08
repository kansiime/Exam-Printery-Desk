"use client";
import { HistoryFeed } from "@/components/HistoryFeed";
import { Shell } from "@/components/Shell";
import { PageHead } from "@/components/ui";

export default function HistoryPage() {
  return (
    <Shell allow={["owner"]}>{() => (
      <>
        <PageHead title="Change history" sub="Every record created, changed or cancelled, and every sign-in: who did it, when, and what the old and new values were. Nothing here can be edited." />
        <HistoryFeed />
      </>
    )}</Shell>
  );
}
