"use client";
import { MyDashboard } from "@/components/MyDashboard";
import { useCallback, useEffect, useState } from "react";
import { Shell } from "@/components/Shell";
import { CancelOrReport, EmptyCard, ErrorNote, Feed, Kpi, PageHead, PhotoInput, Pill, T, useAction, useToast } from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import { fmt, today, ugx, when } from "@/lib/format";
import { discard, flush, listPending, submitVisit } from "@/lib/outbox";
import { useData } from "@/lib/session";
import { RequestMoreCopies } from "@/components/CopyRequests";
import { SalesReportDownload } from "@/components/SalesReport";
import { CloseMyDay } from "@/components/DayClose";
import { ReceiptButton, ReceiptDialog } from "@/components/Receipt";
import { ClassSplit, type Split, splitForm, splitTotal } from "@/components/ClassSplit";
import { SchoolPicker } from "@/components/SchoolPicker";
import { allocate, mergeParts, rank } from "@/components/StockMoves";
import { PeriodSummary } from "@/components/PeriodSummary";

type Holding = { exam: number; name: string; level: string; qty: number; price: number; numbered: boolean };
type Issue = { id: number; exam_name: string; qty: number | null; created_at: string; by: string; by_role: string; handed_at: string | null; sales_count: number | null; count_tries: number; disputed: boolean };
type Field = { holding: number; sold: number; cash_held: number; debt: number; momo: number; holding_by_exam: Holding[]; pending_issues: Issue[]; pending_returns: PendingReturn[]; handed_back: HandedBack[] };
type PendingReturn = { id: number; exam_name: string; by: string; created_at: string; count_tries: number };
type HandedBack = { id: number; exam_name: string; sales_count: number; created_at: string; count_tries: number };
type School = { id: number; name: string; district: string };
type Visit = { id: number; school_name: string; exam_name: string; copies: number; paid: number; debt: number; price_status: string; date: string; confirmation: string };

export default function FieldPage() {
  return <Shell allow={["sales"]}>{() => <FieldScreen />}</Shell>;
}

function FieldScreen() {
  const sum = useData<Field>("summary/field");
  const schools = useData<School[]>("schools");
  const visits = useData<Visit[]>("visits");
  const toast = useToast();
  const [receiptFor, setReceiptFor] = useState<number | null>(null);
  const [pending, setPending] = useState<Awaited<ReturnType<typeof listPending>>>([]);
  const reload = useCallback(() => { sum.reload(); schools.reload(); visits.reload(); }, [sum, schools, visits]);

  const refreshOutbox = useCallback(async () => setPending(await listPending().catch(() => [])), []);
  const sendWaiting = useCallback(async () => {
    const r = await flush();
    if (r.sent) { toast(`${r.sent} saved visit${r.sent > 1 ? "s" : ""} sent`); reload(); }
    refreshOutbox();
  }, [toast, reload, refreshOutbox]);

  useEffect(() => {
    refreshOutbox();
    if (navigator.onLine) sendWaiting();
    window.addEventListener("online", sendWaiting);
    return () => window.removeEventListener("online", sendWaiting);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const s = sum.data;
  return (
    <>
      <ErrorNote error={sum.error} />
      <MyDashboard />

      {!!(s?.pending_returns?.length || s?.handed_back?.length) && (
        <section className="block"><h3>Copies you handed back</h3>
          {s.handed_back?.map((x) => (
            <div className="ticket" key={"h" + x.id}>
              <div className="head"><div className="t"><div className="no">HANDED OVER {when(x.created_at).toUpperCase()}</div><h3>{x.exam_name}</h3></div>
                <div style={{ textAlign: "right" }}><div className="big" style={{ fontSize: "1.3rem" }}>{fmt(x.sales_count)}</div><div className="mini">your count</div></div></div>
              {x.count_tries > 0
                ? <div className="banner bad" style={{ margin: 0 }}><b>The store keeper&apos;s count didn&apos;t match yours.</b> Count the copies again together. If it still doesn&apos;t match, the owner will decide.</div>
                : <span className="mini"><Pill cls="p-fold">Waiting for the store keeper</Pill> They count the copies without seeing your number. The return is done when the counts match.</span>}
            </div>
          ))}
          {s.pending_returns.map((x) => <ReturnTicket key={x.id} x={x} onDone={reload} />)}
        </section>
      )}

      {!!s?.pending_issues.length && (
        <section className="block"><h3>Copies issued to you</h3>
          {s.pending_issues.map((x) => <IssueTicket key={x.id} x={x} onDone={reload} />)}
        </section>
      )}


      {!!pending.length && (
        <section className="panel">
          <h3>Waiting to send ({pending.length})</h3>
          <Feed empty="" items={pending.map((p) => ({
            key: p.client_id, at: p.savedAt,
            text: <>{String(p.values.copies)} copies · {String(p.values["new_school.name"] || schools.data?.find((x) => String(x.id) === String(p.values.school))?.name || "school")}{p.error && <><br /><span style={{ color: "var(--bad)" }}>Not accepted: {p.error}</span></>}</>,
            act: p.error ? <button type="button" className="danger" onClick={async () => { await discard(p.client_id); refreshOutbox(); }}>Remove</button> : undefined,
          }))} />
          <div><button type="button" className="ghost" onClick={sendWaiting}>Send now</button></div>
        </section>
      )}

      <CloseMyDay onDone={reload} />

      {s && !s.holding_by_exam.length ? <EmptyCard icon="box">You hold no copies right now. Ask the store keeper to issue some, then accept them here to start recording school visits.</EmptyCard> :
      <VisitForm holding={s?.holding_by_exam ?? []} schools={schools.data ?? []} recent={(visits.data ?? []).map((v) => v.school_name)} onSaved={(how, id) => { toast(how === "sent" ? "Visit saved" : "No network. Visit saved on your phone and will send later. Send the receipt once it has gone."); if (id) setReceiptFor(id); reload(); refreshOutbox(); }} />}
      {receiptFor && <ReceiptDialog kind="sale" id={receiptFor} onClose={() => setReceiptFor(null)} />}

      {!!s?.holding_by_exam.length && <HandBack holding={s.holding_by_exam} onDone={reload} />}

      <RequestMoreCopies who="sales" />

      <PeriodSummary title="What I received and sold in a period" />

      <section className="panel"><h3>My sales report</h3>
        <p className="mini" style={{ margin: 0 }}>A PDF of what you received from the store, sold to each school, collected, handed in, and what schools still owe you.</p>
        <SalesReportDownload />
      </section>

      <section className="panel"><h3>My recent visits</h3>
        <Feed empty="No visits recorded yet." items={(visits.data ?? []).slice(0, 15).map((v) => ({
          key: v.id, at: v.date,
          text: <><b>{v.school_name}</b> · {fmt(v.copies)} copies · paid {ugx(v.paid)}{v.debt > 0 && <> · <span style={{ color: "var(--bad)" }}>owes {ugx(v.debt)}</span></>}<br />
            <span className="mini">{v.exam_name}{v.price_status === "pending" ? " · discount waiting for owner" : v.price_status === "rejected" ? " · discount rejected, set price applies" : ""}{v.confirmation === "confirmed" ? " · school confirmed by SMS" : v.confirmation === "disputed" ? " · school disputed by SMS" : ""}</span></>,
          act: <><ReceiptButton kind="sale" id={v.id} /><CancelOrReport type="visit" id={v.id} onDone={reload} /></>,
        }))} />
      </section>
    </>
  );
}

function VisitForm({ holding, schools, recent, onSaved }: { holding: Holding[]; schools: School[]; recent: string[]; onSaved: (how: "sent" | "queued", id?: number) => void }) {
  const { busy, run } = useAction();
  const [examId, setExamId] = useState<number | "">("");
  const [schoolId, setSchoolId] = useState("");
  const [copies, setCopies] = useState("");
  const [paid, setPaid] = useState("0");
  const [paidTouched, setPaidTouched] = useState(false);
  const [method, setMethod] = useState("cash");
  const [photo, setPhoto] = useState<Blob | null>(null);
  const [formKey, setFormKey] = useState(0);
  const [newName, setNewName] = useState("");
  const [split, setSplit] = useState<Split>({});
  const setCopiesTo = (v: string) => { setCopies(v); if (!paidTouched && exam) setPaid(String(Number(v || 0) * exam.price)); };
  const exam = holding.find((h) => h.exam === examId) ?? holding[0];
  const total = Number(copies || 0) * (exam?.price ?? 0);
  const owes = total - Number(paid || 0);

  return (
    <section className="panel"><h3>Record a school visit</h3>
      <form key={formKey} onSubmit={async (e) => {
        e.preventDefault();
        const f = new FormData(e.currentTarget);
        if (!exam) return;
        if (!schoolId) return run(async () => { throw new Error("Find the school first, or add it as a new school."); });
        if (!photo) return run(async () => { throw new Error("Take a photo of the delivery note signed by the school."); });
        const values: Record<string, unknown> = {
          exam: exam.exam, date: f.get("date"), copies, paid, method, momo_id: f.get("momo_id"),
          note_no: f.get("note_no"), serials: f.get("serials"), due: f.get("due"), notes: f.get("notes"),
          classes: exam.level ? "" : splitForm(split),
        };
        if (schoolId === "__new") {
          Object.assign(values, { "new_school.name": f.get("ns_name"), "new_school.district": f.get("ns_district"), "new_school.contact": f.get("ns_contact"),
            "new_school.phone": f.get("ns_phone"), "new_school.candidates": f.get("ns_candidates") || 0 });
        } else values.school = schoolId;
        let how: "sent" | "queued" = "sent";
        let savedId: number | undefined;
        const ok = await run(async () => {
          const pos = await where();
          if (pos) { values.latitude = pos.lat; values.longitude = pos.lng; }
          const r = await submitVisit(values, photo);
          how = r.how;
          savedId = r.id;
        });
        if (ok) { setCopies(""); setPaid("0"); setPaidTouched(false); setPhoto(null); setSchoolId(""); setNewName(""); setSplit({}); setMethod("cash"); setFormKey((k) => k + 1); onSaved(how, savedId); }
      }}>
        <div className="grid2">
          <label>Exam<select value={exam?.exam ?? ""} onChange={(e) => { setExamId(Number(e.target.value)); setSplit({}); }} required>
            {holding.length ? holding.map((h) => <option key={h.exam} value={h.exam}>{h.name} ({fmt(h.qty)} with you)</option>) : <option value="">You hold no copies</option>}
          </select></label>
          <label>Date<input name="date" type="date" required defaultValue={today()} /></label>
        </div>
        <div className="field-label">School
          <SchoolPicker schools={schools} recent={recent} value={schoolId} onChange={(v, typed) => { setSchoolId(v); if (typed !== undefined) setNewName(typed); }} />
        </div>
        {schoolId === "__new" && (
          <div className="panel" style={{ background: "var(--paper)" }}>
            <p className="mini">Next time, just type its name in the school search to find it.</p>
            <div className="grid2">
              <label>School name<input name="ns_name" required value={newName} onChange={(e) => setNewName(e.target.value)} placeholder="e.g. St. Mary's SS Kisubi" /></label>
              <label>District<input name="ns_district" placeholder="e.g. Wakiso" /></label>
            </div>
            <div className="grid3">
              <label>Contact person<input name="ns_contact" placeholder="e.g. Director of Studies" /></label>
              <label>Phone<input name="ns_phone" type="tel" inputMode="tel" placeholder="07…" /></label>
              <label>Number of candidates<input name="ns_candidates" type="number" min={0} inputMode="numeric" /></label>
            </div>
          </div>
        )}
        <div className="grid3">
          <label>Copies sold<input type="number" min={1} inputMode="numeric" required value={copies} onChange={(e) => setCopiesTo(e.target.value)} />{!!Number(copies) && exam && <span className="topay">Amount to pay: UGX {fmt(Number(copies) * exam.price)}</span>}</label>
          <label>Price per copy (UGX)<input value={exam ? fmt(exam.price) : ""} readOnly aria-readonly="true" tabIndex={-1} style={{ background: "var(--surface)", color: "var(--muted)" }} /><span className="mini">Set by the owner</span></label>
          <label>Paid now (UGX)<input type="number" min={0} inputMode="numeric" required value={paid} onChange={(e) => { setPaid(e.target.value); setPaidTouched(true); }} /><span className="mini">Change it only if the school pays part</span></label>
        </div>
        {exam && !exam.level && <ClassSplit value={split} what="copies sold" onChange={(v) => { setSplit(v); const n = splitTotal(v); if (n) setCopiesTo(String(n)); }} />}
        {exam?.numbered && <label>Serial numbers given to this school<input name="serials" required placeholder="e.g. 001-030" /></label>}
        <div className="grid2">
          <label>Paid by<select value={method} onChange={(e) => setMethod(e.target.value)}><option value="cash">Cash</option><option value="momo">Mobile money (to business number)</option><option value="unpaid">Not paid yet</option></select></label>
          <label>Promised to pay by (if owing)<input name="due" type="date" /></label>
        </div>
        {method === "momo" && <label>Mobile money transaction ID<input name="momo_id" required placeholder="From the payment SMS" /></label>}
        <div className="grid2">
          <label>Delivery note number<input name="note_no" required placeholder="From the delivery note book" /></label>
          <PhotoInput id="note-photo" label="Photo of the delivery note signed by the school" value={photo} onChange={setPhoto} />
        </div>
        <label>Notes (optional)<textarea name="notes" placeholder="e.g. wants S.3 papers next term" /></label>
        <div className="calc">
          <div>Total<b>{fmt(total)}</b></div><div>Paid<b>{fmt(Number(paid || 0))}</b></div>
          <div>Owes<b style={{ color: owes > 0 ? "var(--bad)" : "var(--good)" }}>{fmt(Math.max(owes, 0))}</b></div>
        </div>
        <p className="mini" style={{ margin: 0 }}>Your location is saved with the visit. Allow location if your phone asks.</p>
        <div><button disabled={busy || !holding.length}><T>Save visit</T></button></div>
      </form>
    </section>
  );
}

/** The phone's location when the visit is saved, so the owner can see it was recorded at the school. */
function where(): Promise<{ lat: string; lng: string } | null> {
  return new Promise((resolve) => {
    if (!("geolocation" in navigator)) return resolve(null);
    navigator.geolocation.getCurrentPosition(
      (p) => resolve({ lat: p.coords.latitude.toFixed(6), lng: p.coords.longitude.toFixed(6) }),
      () => resolve(null),
      { enableHighAccuracy: true, timeout: 8000, maximumAge: 120000 },
    );
  });
}

/** The sales person's own count of copies they handed back to the store (blind: they don't see the store's number). */
function HandBack({ holding, onDone }: { holding: Holding[]; onDone: () => void }) {
  const { busy, run } = useAction();
  const [qty, setQty] = useState<Record<string, string>>({});
  const n = (key: string) => Math.max(0, Math.floor(Number(qty[key] || 0)));
  const rows = mergeParts(holding.map((h) => ({ id: h.exam, name: h.name, avail: h.qty }))).map((m) => ({ ...m, qty: m.avail }));
  const groups = new Map<string, typeof rows>();
  for (const r of rows) groups.set(r.group, [...(groups.get(r.group) ?? []), r]);
  const picked = rows.filter((r) => n(r.key) > 0);
  const total = picked.reduce((t, r) => t + n(r.key), 0);
  const held = rows.reduce((t, r) => t + r.qty, 0);
  const over = rows.find((r) => n(r.key) > r.qty);
  return (
    <section className="panel stockmoves"><h3>Hand back copies</h3>
      <p className="mini" style={{ margin: 0 }}>Bringing unsold copies back to the store? Count each class, give them to the store keeper, then tap “Handed over”. Leave a class empty to keep it. The store keeper counts them too, without seeing your numbers.</p>
      <form onSubmit={async (e) => {
        e.preventDefault();
        const ok = await run(() => api("returns/hand-back", { body: { rows: picked.flatMap((r) => allocate(r.parts, n(r.key)).map((a) => ({ exam: a.id, counted: a.qty }))) } }),
          `Handed over ${fmt(total)} copies. The store keeper now counts them.`);
        if (ok) { setQty({}); onDone(); }
      }}>
        <div className="tablewrap"><table className="movetable">
          <thead><tr><th>Class</th><th className="n">You hold</th>
            <th className="n"><span className="hide-sm">Copies you hand back</span><span className="show-sm">Back</span></th>
            <th className="n hide-sm">You keep</th></tr></thead>
          <tbody>
            {[...groups.entries()].map(([g, rs]) => [
              <tr key={"g" + g} className="grp"><td colSpan={4}>{g}</td></tr>,
              ...rs.sort((a, b) => rank(a.cls) - rank(b.cls)).map((r) => {
                const v = n(r.key), bad = v > r.qty;
                return (
                  <tr key={r.key} className={v ? "filled" : ""}>
                    <td><b>{r.cls}</b>{r.parts.length > 1 && <span className="mini orders"> · {r.parts.length} orders</span>}</td>
                    <td className="n">{fmt(r.qty)}</td>
                    <td className="n"><input type="number" min={0} inputMode="numeric" placeholder="0" value={qty[r.key] ?? ""} className={bad ? "bad" : ""}
                      aria-label={`Copies you hand back: ${r.group} ${r.cls}`} onChange={(e) => setQty({ ...qty, [r.key]: e.target.value })} /></td>
                    <td className={`n hide-sm ${bad ? "bad" : "muted"}`}>{fmt(r.qty - v)}</td>
                  </tr>
                );
              }),
            ])}
          </tbody>
          <tfoot><tr><td>Total</td><td className="n">{fmt(held)}</td><td className="n">{fmt(total)}</td><td className="n hide-sm">{fmt(held - total)}</td></tr></tfoot>
        </table></div>
        <div className="movefoot">
          <span className={`mini ${over ? "badtext" : ""}`}>{over ? `${over.cls}: you hold only ${fmt(over.qty)} copies.`
            : picked.length ? `${picked.length} class${picked.length > 1 ? "es" : ""} · ${fmt(total)} copies back to the store` : "Type a number in at least one class."}</span>
          <button disabled={busy || !total || !!over}><T>{total ? `Handed over ${fmt(total)} copies` : "Handed over"}</T></button>
        </div>
      </form>
    </section>
  );
}

function IssueTicket({ x, onDone }: { x: Issue; onDone: () => void }) {
  const { busy, run } = useAction();
  const toast = useToast();
  const [again, setAgain] = useState(x.count_tries > 0);
  const fromBoss = !!x.by_role && x.by_role !== "store";
  if (x.disputed) return (
    <div className="ticket">
      <div className="head"><div className="t"><div className="no">GIVEN {when(x.created_at).toUpperCase()} BY {x.by.toUpperCase()}</div><h3>{x.exam_name}</h3></div><Pill cls="p-bad">Waiting for owner</Pill></div>
      <span className="mini">Your count still didn&apos;t match after counting again, so the owner will decide the right number. You can&apos;t sell these copies until then.</span>
    </div>
  );
  if (!x.handed_at) return (
    <div className="ticket">
      <div className="head"><div className="t"><div className="no">GIVEN {when(x.created_at).toUpperCase()} BY {x.by.toUpperCase()}</div><h3>{x.exam_name}</h3></div><Pill cls="p-fold">Collect at the store</Pill></div>
      <span className="mini">{x.by} gave you these copies. Go to the store to collect them. Once the store keeper taps “Handed over”, count them there and enter your count here.</span>
      <div><button type="button" className="ghost" onClick={onDone}>Check again</button></div>
    </div>
  );
  return (
    <div className="ticket">
      <div className="head"><div className="t"><div className="no">GIVEN {when(x.created_at).toUpperCase()} BY {x.by.toUpperCase()}</div><h3>{x.exam_name}</h3></div>
        {again ? <Pill cls="p-bad">Count again</Pill> : <Pill cls="p-fold">Count them</Pill>}</div>
      {again && <div className="banner bad" style={{ margin: 0 }}><b>Your count didn&apos;t match what was issued.</b> Nothing was accepted. Count the copies again together with the store keeper, then enter the new count. If it still doesn&apos;t match, the owner will decide.</div>}
      {!again && fromBoss && <span className="mini">The store keeper has handed them over. Count them now, in front of the store keeper.</span>}
      <form className="row" onSubmit={async (e) => {
        e.preventDefault();
        const form = e.currentTarget;
        const counted = Number(new FormData(form).get("counted"));
        let res: { matched?: boolean; disputed?: boolean } | null = null;
        const ok = await run(async () => {
          try { res = await api(`issues/${x.id}/accept`, { body: { counted } }); }
          catch (err) {
            if (err instanceof ApiError && err.status === 400 && (err.fields.counted || "").startsWith("Your count doesn")) { setAgain(true); form.reset(); res = { matched: false }; return; }
            throw err;
          }
        });
        if (!ok) return;
        const r = res as { matched?: boolean; disputed?: boolean } | null;
        if (r?.disputed) { toast("Still doesn't match. Sent to the owner to decide."); onDone(); }
        else if (r?.matched === false) toast("Count doesn't match. Count again together with the store keeper.");
        else { toast("Your count matches. The copies are now yours."); onDone(); }
      }}>
        <input name="counted" type="number" min={0} inputMode="numeric" required placeholder="How many did you count?" style={{ maxWidth: 220 }} aria-label="Copies you counted" />
        <button disabled={busy}><T>Confirm my count</T></button>
      </form>
      <span className="mini">Count every copy yourself. The copies become yours only when your count matches what was issued.</span>
    </div>
  );
}

function ReturnTicket({ x, onDone }: { x: PendingReturn; onDone: () => void }) {
  const { busy, run } = useAction();
  const toast = useToast();
  const [again, setAgain] = useState(x.count_tries > 0);
  return (
    <div className="ticket">
      <div className="head"><div className="t"><div className="no">TAKEN BACK {when(x.created_at).toUpperCase()}{x.by ? ` BY ${x.by.toUpperCase()}` : ""}</div><h3>{x.exam_name}</h3></div>
        {again ? <Pill cls="p-bad">Count again</Pill> : <Pill cls="p-fold">Confirm</Pill>}</div>
      {again && <div className="banner bad" style={{ margin: 0 }}><b>Your count didn&apos;t match the store keeper&apos;s.</b> Nothing was saved. Count the copies again together with the store keeper, then enter the new count. If it still doesn&apos;t match, the owner will decide.</div>}
      <form className="row" onSubmit={async (e) => {
        e.preventDefault();
        const form = e.currentTarget;
        const counted = Number(new FormData(form).get("counted"));
        let res: { matched?: boolean; disputed?: boolean; accepted_at?: string | null } | null = null;
        const ok = await run(async () => {
          try { res = await api(`returns/${x.id}/confirm`, { body: { counted } }); }
          catch (err) {
            if (err instanceof ApiError && err.status === 400 && (err.fields.counted || "").startsWith("Your count doesn")) { setAgain(true); form.reset(); res = { matched: false }; return; }
            throw err;
          }
        });
        if (!ok) return;
        const r = res as { matched?: boolean; disputed?: boolean; accepted_at?: string | null } | null;
        if (r?.disputed) { toast("Still doesn't match. Sent to the owner to decide."); onDone(); }
        else if (r?.matched === false) toast("Count doesn't match. Count again together.");
        else { toast("Counts match. The return is done."); onDone(); }
      }}>
        <input name="counted" type="number" min={0} inputMode="numeric" required placeholder="How many did you hand back?" style={{ maxWidth: 240 }} aria-label="Copies you handed back" />
        <button disabled={busy}><T>Confirm my count</T></button>
      </form>
      <span className="mini">Count the copies yourself as you hand them over. The return is done only when your count matches the store keeper&apos;s.</span>
    </div>
  );
}
