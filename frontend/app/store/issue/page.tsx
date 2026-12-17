"use client";
import Link from "next/link";
import { Shell } from "@/components/Shell";
import { ErrorNote, Pill } from "@/components/ui";
import { fmt, when } from "@/lib/format";
import { type Me } from "@/lib/session";
import { StockMoves } from "@/components/StockMoves";
import { HandOver, WaitingElsewhere, useStoreData } from "@/components/StoreWork";

export default function IssuePage() {
  return <Shell allow={["store", "owner"]}>{(me) => <Issue me={me} />}</Shell>;
}

/** Copies going out of the store to sales people. */
function Issue({ me }: { me: Me }) {
  const { sum, exams, sales, reload, toHand, toCountBack } = useStoreData();
  const boss = me.role !== "store";
  return (
    <>
      <ErrorNote error={sum.error} />
      <p className="pagelead">{boss
        ? <>Give copies from the store to sales people. The store keeper hands them over; the sales person counts them at the store.</>
        : <>Copies going <b>out</b> of the store to sales people. Copies coming back are on the <Link href="/store/returns">Returns</Link> page.</>}</p>
      {!!toHand.length && (
        <section className="block">
          <div className="sectiontitle"><h2>Copies to hand over</h2><span className="tabcount">{toHand.length}</span></div>
          <p className="mini" style={{ margin: 0 }}>The owner or manager gave these copies to sales people. When the sales person comes, give them the copies and tap “Handed over”. They then count the copies in front of you and enter their count on their phone.</p>
          {toHand.map((x) => (
            <div className="ticket" key={x.id}>
              <div className="head"><div className="t"><div className="no">GIVEN {when(x.created_at).toUpperCase()} BY {(x.by || "").toUpperCase()}</div><h3>{x.exam_name}</h3></div>
                <div style={{ textAlign: "right" }}><div className="big" style={{ fontSize: "1.3rem" }}>{fmt(x.qty)}</div><div className="mini">for {x.sales_name}</div></div></div>
              {!x.handed_at
                ? <HandOver x={x} onDone={reload} />
                : (x.count_tries ?? 0) > 0
                ? <div className="banner bad" style={{ margin: 0 }}><b>{x.sales_name}&apos;s count didn&apos;t match.</b> Count the copies again together, then {x.sales_name} enters the new count. If it still doesn&apos;t match, the owner decides.</div>
                : <span className="mini"><Pill cls="p-ready">Handed over</Pill> {when(x.handed_at)}{x.handed_by_name ? ` by ${x.handed_by_name}` : ""}. Waiting for {x.sales_name} to count them.</span>}
            </div>
          ))}
        </section>
      )}
      <section className="block">
        <h3>{boss ? "Give copies to a sales person" : "Issue copies to a sales person"}</h3>
        <StockMoves only="issue" boss={boss} exams={exams} sales={sales} onDone={reload} />
      </section>
      {!boss && <WaitingElsewhere items={[{ count: toCountBack.length, text: "of copies handed back, waiting to be counted", href: "/store/returns", go: "Returns" }]} />}
    </>
  );
}
