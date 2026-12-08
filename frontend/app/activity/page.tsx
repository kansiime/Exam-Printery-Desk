"use client";
import { HistoryFeed } from "@/components/HistoryFeed";
import { Shell } from "@/components/Shell";
import { PageHead } from "@/components/ui";

/** Everyone's own record of what they did under their name, so each person can check it. */
export default function ActivityPage() {
  return (
    <Shell allow={["owner", "printer", "store", "sales"]}>{(me) => (
      <>
        <PageHead title="My activity" sub={`Everything recorded under your name (${me.username}), and each time someone signed in to your account. Your manager sees this too. If something here wasn't you, change your password and tell your manager.`} />
        <HistoryFeed mine />
      </>
    )}</Shell>
  );
}
