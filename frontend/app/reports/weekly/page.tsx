"use client";
import { Shell } from "@/components/Shell";
import { DataTable, ErrorNote, PageHead, Pill, useAction, useToast } from "@/components/ui";
import { api, download } from "@/lib/api";
import { when } from "@/lib/format";
import { type Me, isAdmin, isBoss, useData } from "@/lib/session";

type Row = { id: number; name: string; mine: boolean; kind: string; branch: string; start: string; end: string; created_at: string; emailed_to: string; email_error: string };
type Data = { next: string; on: boolean; email: boolean; items: Row[] };

const day = (d: string) => new Date(d + "T12:00:00").toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });

export default function WeeklyPage() {
  return <Shell allow={["owner", "printer", "store", "sales"]}>{(me) => <Weekly me={me} />}</Shell>;
}

function Weekly({ me }: { me: Me }) {
  const data = useData<Data>("weekly-reports");
  const toast = useToast();
  const { busy, run } = useAction();
  const d = data.data;
  const boss = isBoss(me);
  const get = (r: Row) => download(`weekly-reports/${r.id}/file`, `weekly-report-${r.name}-${r.start}.pdf`).catch((e) => toast(e.message));

  return (
    <>
      <ErrorNote error={data.error} />
      <PageHead title="Weekly reports" sub={d ? (d.on
        ? <>Every person&apos;s report for the week (Monday to Sunday) is made and sent automatically at {d.next}. {d.email ? "It is also emailed as a PDF to everyone with an email address on Team." : "You get a message in the app and on your phone when it is ready."}</>
        : <>Weekly reports are switched off.</>) : ""}>
        {boss && <div className="row noprint">
          <button type="button" className="ghost" disabled={busy}
            onClick={async () => {
              let made = 0;
              if (await run(async () => { made = (await api<{ made: number }>("weekly-reports/send-now", { body: {} })).made; })) {
                toast(made ? `${made} reports made and sent` : "Everyone already has last week's report");
                data.reload();
              }
            }}>
            Send last week&apos;s now</button>
        </div>}
      </PageHead>
      <section className="block">
        <DataTable<Row> rows={d?.items ?? []} rowKey={(r) => r.id}
          empty="No weekly reports yet. The first ones are sent on the next sending day."
          columns={[
            { label: "Week", cell: (r) => <b>{day(r.start)} – {day(r.end)}</b> },
            ...(boss ? [{ label: "Person", cell: (r: Row) => <>{r.name}{r.mine && <> <Pill cls="p-done">You</Pill></>}{isAdmin(me) && r.branch ? <><br /><span className="mini">{r.branch}</span></> : null}</> }] : []),
            { label: "Report", cell: (r) => r.kind },
            { label: "Sent", cell: (r) => <>{when(r.created_at)}{r.emailed_to ? <><br /><span className="mini">Emailed to {r.emailed_to}</span></> : null}{r.email_error ? <><br /><b className="bad">Email failed</b></> : null}</> },
            { label: "", cell: (r) => <button type="button" className="ghost" onClick={() => get(r)}>PDF</button> },
          ]} />
      </section>
    </>
  );
}
