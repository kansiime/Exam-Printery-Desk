"use client";
import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { Shell } from "@/components/Shell";
import { PageHead } from "@/components/ui";
import { PrintingWork } from "@/components/PrintingWork";
import type { Me } from "@/lib/session";

export default function PrintPage() {
  return <Shell allow={["printer", "owner"]}>{(me) => <Print me={me} />}</Shell>;
}

function Print({ me }: { me: Me }) {
  const router = useRouter();
  const boss = me.role !== "printer";
  // Owners and managers order and print on one page.
  useEffect(() => { if (boss) router.replace("/owner/series?tab=print"); }, [boss, router]);
  if (boss) return null;
  return (
    <>
      <PageHead title="Printing" />
      <PrintingWork me={me} />
    </>
  );
}
