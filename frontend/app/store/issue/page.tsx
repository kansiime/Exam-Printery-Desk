"use client";
import Link from "next/link";
import { Shell } from "@/components/Shell";
import { ErrorNote } from "@/components/ui";
import { type Me } from "@/lib/session";
import { StockMoves } from "@/components/StockMoves";
import { HandOverTable, IssuedTable, WaitingElsewhere, useStoreData } from "@/components/StoreWork";
import { CancelOrReport } from "@/components/ui";

export default function IssuePage() {
  return <Shell allow={["store", "owner"]}>{(me) => <Issue me={me} />}</Shell>;
}

/** Copies going out of the store to sales people. */
function Issue({ me }: { me: Me }) {
  const { sum, issues, exams, sales, reload, toHand, toCountBack } = useStoreData();
  const boss = me.role !== "store";
  return (
    <>
      <ErrorNote error={sum.error} />
      <p className="pagelead">{boss
        ? <>Give copies from the store to sales people. The store keeper hands them over; the sales person counts them at the store.</>
        : <>Copies going <b>out</b> of the store to sales people. Copies coming back are on the <Link href="/store/returns">Returns</Link> page.</>}</p>
      {!!toHand.length && <HandOverTable items={toHand} onDone={reload} canHand={!boss} />}
      <section className="block">
        <h3>{boss ? "Give copies to a sales person" : "Issue copies to a sales person"}</h3>
        <StockMoves only="issue" boss={boss} exams={exams} sales={sales} onDone={reload} />
      </section>
      <section className="block">
        <h3>Copies given out</h3>
        <IssuedTable issues={issues.data ?? []} act={(x) => <CancelOrReport type="issue" id={x.id} onDone={reload} />} />
      </section>
      {!boss && <WaitingElsewhere items={[{ count: toCountBack.length, text: "of copies handed back, waiting to be counted", href: "/store/returns", go: "Returns" }]} />}
    </>
  );
}
