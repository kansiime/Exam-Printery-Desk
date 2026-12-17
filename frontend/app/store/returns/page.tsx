"use client";
import Link from "next/link";
import { Shell } from "@/components/Shell";
import { ErrorNote } from "@/components/ui";
import { StockMoves } from "@/components/StockMoves";
import { CountBack, CountBackTable, WaitingElsewhere, useStoreData } from "@/components/StoreWork";

export default function ReturnsPage() {
  return <Shell allow={["store", "owner"]}>{(me) => <Returns keeper={me.role === "store"} />}</Shell>;
}

/** Copies coming back into the store from sales people. */
function Returns({ keeper }: { keeper: boolean }) {
  const { sum, exams, sales, reload, toCountBack, toHand } = useStoreData();
  // Exams that need serial numbers or a split by class keep their own card; the rest go in one table.
  const needsMore = (id?: number) => { const e = exams.find((x) => x.id === id); return !e || e.numbered || !e.level; };
  const special = toCountBack.filter((x) => needsMore(x.exam));
  const simple = toCountBack.filter((x) => !needsMore(x.exam));
  return (
    <>
      <ErrorNote error={sum.error} />
      <p className="pagelead">Copies coming <b>back</b> into the store from sales people. Copies going out are on the <Link href="/store/issue">Issue copies</Link> page.</p>
      {keeper && !!simple.length && <CountBackTable items={simple} onDone={reload} />}
      {keeper && special.map((x) => <CountBack key={x.id} x={x} exam={exams.find((e) => e.id === x.exam)} onDone={reload} />)}
      {!keeper && !!toCountBack.length && <section className="block"><h3>Copies handed back, waiting for the store keeper&apos;s count</h3>
        {toCountBack.map((x) => <div className="ticket" key={x.id}><div className="head"><div className="t"><div className="no">HANDED BACK BY {x.sales_name.toUpperCase()}</div><h3>{x.exam_name}</h3></div></div></div>)}
      </section>}
      {!toCountBack.length && <section className="block"><h3>Copies handed back to count</h3>
        <p className="mini" style={{ margin: 0 }}>Nothing to count. When a sales person taps “Handed over” on their phone, the copies appear here.</p></section>}
      {keeper && <section className="block">
        <h3>Record copies a sales person brings back</h3>
        <p className="mini" style={{ margin: 0 }}>Use this when the sales person hasn&apos;t entered the return on their phone. You count first; they then enter their own count.</p>
        <StockMoves only="return" exams={exams} sales={sales} onDone={reload} />
      </section>}
      <WaitingElsewhere items={[{ count: toHand.filter((x) => !x.handed_at).length, text: "of copies waiting to be handed over", href: "/store/issue", go: "Issue copies" }]} />
    </>
  );
}
