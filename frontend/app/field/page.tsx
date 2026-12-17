"use client";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Shell } from "@/components/Shell";
import { CancelOrReport, EmptyCard, ErrorNote, Feed, PhotoInput, T, useAction, useToast } from "@/components/ui";
import { api, toForm } from "@/lib/api";
import { fmt, today, ugx } from "@/lib/format";
import { discard, flush, listPending, submitVisit } from "@/lib/outbox";
import { useData } from "@/lib/session";
import { CloseMyDay } from "@/components/DayClose";
import { ReceiptButton, ReceiptDialog } from "@/components/Receipt";
import { type Part, allocate, mergeParts, rank } from "@/components/StockMoves";
import { SchoolPicker } from "@/components/SchoolPicker";
import { type Field, type Holding } from "@/components/FieldCopies";

type School = { id: number; name: string; district: string };
type Visit = { id: number; note_no: string; note_photo: string | null; school_name: string; exam_name: string; copies: number; paid: number; debt: number; price_status: string; date: string; confirmation: string };

export default function FieldPage() {
  return <Shell allow={["sales"]}>{() => <FieldScreen />}</Shell>;
}

function FieldScreen() {
  const sum = useData<Field>("summary/field");
  const schools = useData<School[]>("schools");
  const visits = useData<Visit[]>("visits");
  const toast = useToast();
  const [receiptFor, setReceiptFor] = useState<{ id: number; many: boolean } | null>(null);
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

      {s && !s.holding_by_exam.length ? <EmptyCard icon="box">You hold no copies right now. Ask the store keeper to issue some, then count and accept them on the My copies page to start recording school visits.</EmptyCard> :
      <VisitForm holding={s?.holding_by_exam ?? []} schools={schools.data ?? []} recent={(visits.data ?? []).map((v) => v.school_name)} onSaved={(how, id, many, note) => { toast(how === "sent" ? `Visit saved. Delivery note ${note ?? ""}`.trim() : "No network. Visit saved on your phone; it gets its delivery note number when it sends."); if (id) setReceiptFor({ id, many: !!many }); reload(); refreshOutbox(); }} />}
      {/* Several classes: the invoice lists them all and what was paid; a sales receipt covers one class only. */}
      {receiptFor && (receiptFor.many
        ? <ReceiptDialog kind="invoice" id={receiptFor.id} both={false} onClose={() => setReceiptFor(null)} />
        : <ReceiptDialog kind="sale" id={receiptFor.id} onClose={() => setReceiptFor(null)} />)}

      <section className="panel"><h3>My recent visits</h3>
        <Feed empty="No visits recorded yet." items={(visits.data ?? []).slice(0, 15).map((v) => ({
          key: v.id, at: v.date,
          text: <><b>{v.school_name}</b> · {fmt(v.copies)} copies · paid {ugx(v.paid)}{v.debt > 0 && <> · <span style={{ color: "var(--bad)" }}>owes {ugx(v.debt)}</span></>}<br />
            <span className="mini">{v.exam_name}{v.note_no ? ` · delivery note ${v.note_no}` : ""}{v.price_status === "pending" ? " · discount waiting for owner" : v.price_status === "rejected" ? " · discount rejected, set price applies" : ""}{v.confirmation === "confirmed" ? " · school confirmed by SMS" : v.confirmation === "disputed" ? " · school disputed by SMS" : ""}</span></>,
          act: <>{!v.note_photo && <AddSignedPhoto id={v.id} onDone={reload} />}<ReceiptButton kind="invoice" id={v.id} /><ReceiptButton kind="sale" id={v.id} /><CancelOrReport type="visit" id={v.id} onDone={reload} /></>,
        }))} />
      </section>
    </>
  );
}

type SellRow = { key: string; group: string; cls: string; avail: number; price: number; numbered: boolean; parts: (Part & { item: Holding })[] };

/** One school visit, many classes: type the copies sold for each class, like the store's table. */
function VisitForm({ holding, schools, recent, onSaved }: { holding: Holding[]; schools: School[]; recent: string[]; onSaved: (how: "sent" | "queued", id?: number, many?: boolean, note?: string) => void }) {
  const { busy, run } = useAction();
  const [schoolId, setSchoolId] = useState("");
  const [qty, setQty] = useState<Record<string, string>>({});
  const [serials, setSerials] = useState<Record<string, string>>({});
  const [paid, setPaid] = useState("");
  const [method, setMethod] = useState("cash");
  const [photo, setPhoto] = useState<Blob | null>(null);
  const [formKey, setFormKey] = useState(0);
  const [newName, setNewName] = useState("");

  const rows: SellRow[] = useMemo(() => mergeParts(holding.map((h) => ({ ...h, id: h.exam, avail: h.qty }))).map((m) => ({
    key: m.key, group: m.group, cls: m.cls, avail: m.avail, parts: m.parts,
    price: m.parts[0].item.price, numbered: m.parts.some((p) => p.item.numbered),
  })), [holding]);
  // Every term exam the sales person holds, as heading rows, like the store's table.
  const groups = useMemo(() => {
    const map = new Map<string, SellRow[]>();
    for (const r of rows) map.set(r.group, [...(map.get(r.group) ?? []), r]);
    return [...map.entries()].map(([g, rs]) => [g, rs.sort((a, b) => rank(a.cls) - rank(b.cls))] as const);
  }, [rows]);
  const n = (key: string) => Math.max(0, Math.floor(Number(qty[key] || 0)));
  // Each class's copies come out of its oldest orders first; each order keeps its own price.
  const amount = (r: SellRow) => allocate(r.parts, n(r.key)).reduce((t, a) => t + a.qty * (r.parts.find((p) => p.id === a.id)?.item.price ?? r.price), 0);
  const picked = rows.filter((r) => n(r.key) > 0);
  const copies = picked.reduce((t, r) => t + n(r.key), 0);
  const total = picked.reduce((t, r) => t + amount(r), 0);
  const over = rows.find((r) => n(r.key) > r.avail);
  const paidNow = method === "unpaid" ? 0 : paid === "" ? total : Number(paid);
  const owes = total - paidNow;
  const held = rows.reduce((t, r) => t + r.avail, 0);

  return (
    <section className="panel"><h3>Record a school visit</h3>
      <form key={formKey} onSubmit={async (e) => {
        e.preventDefault();
        const f = new FormData(e.currentTarget);
        if (!copies) return run(async () => { throw new Error("Type the copies sold for at least one class."); });
        if (over) return run(async () => { throw new Error(`${over.cls}: you hold only ${fmt(over.avail)} copies.`); });
        if (!schoolId) return run(async () => { throw new Error("Find the school first, or add it as a new school."); });
        if (paidNow > total) return run(async () => { throw new Error("Paid now can't be more than the total."); });
        const lines = picked.flatMap((r) => allocate(r.parts, n(r.key)).map((a, i) => ({ exam: a.id, copies: a.qty, serials: i === 0 ? serials[r.key] || "" : "" })));
        const values: Record<string, unknown> = {
          lines: JSON.stringify(lines), copies, date: f.get("date"), paid: paidNow, method, momo_id: f.get("momo_id"),
          due: f.get("due"), notes: f.get("notes"),
        };
        if (schoolId === "__new") {
          Object.assign(values, { "new_school.name": f.get("ns_name"), "new_school.district": f.get("ns_district"), "new_school.contact": f.get("ns_contact"),
            "new_school.phone": f.get("ns_phone"), "new_school.candidates": f.get("ns_candidates") || 0 });
        } else values.school = schoolId;
        let how: "sent" | "queued" = "sent";
        let savedId: number | undefined;
        let note: string | undefined;
        const ok = await run(async () => {
          const pos = await where();
          if (pos) { values.latitude = pos.lat; values.longitude = pos.lng; }
          const r = await submitVisit(values, photo, "visits/batch");
          how = r.how;
          savedId = r.id;
          note = r.note;
        });
        if (ok) { setQty({}); setSerials({}); setPaid(""); setPhoto(null); setSchoolId(""); setNewName(""); setMethod("cash"); setFormKey((k) => k + 1); onSaved(how, savedId, lines.length > 1, note); }
      }}>
        <label style={{ maxWidth: 320 }}>Date<input name="date" type="date" required defaultValue={today()} /></label>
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
              <label>Number of candidates (optional)<input name="ns_candidates" type="number" min={0} inputMode="numeric" /></label>
            </div>
          </div>
        )}

        <div className="field-label">Copies sold to this school
          <span className="mini">Type how many copies of each class the school took. Leave a class empty to skip it.</span>
        </div>
        <div className="tablewrap"><table className="movetable selltable">
          <thead><tr>
            <th>Class</th><th className="n">With you</th>
            <th className="n"><span className="hide-sm">Copies sold</span><span className="show-sm">Sold</span></th>
            <th className="n hide-sm">Price</th><th className="n">Amount</th><th className="n hide-sm">Left with you</th>
          </tr></thead>
          <tbody>
            {groups.map(([g, rs]) => [
              <tr key={"g" + g} className="grp"><td colSpan={6}>{g}</td></tr>,
              ...rs.map((r) => {
                const v = n(r.key), bad = v > r.avail;
                return (
                  <tr key={r.key} className={v ? "filled" : ""}>
                    <td><b>{r.cls}</b>{r.parts.length > 1 && <span className="mini orders"> · {r.parts.length} orders</span>}
                      {r.numbered && v > 0 && <input className="serials" placeholder="Serials e.g. 001-040" value={serials[r.key] ?? ""} onChange={(e) => setSerials({ ...serials, [r.key]: e.target.value })} required aria-label={`Serial numbers for ${r.cls}`} />}</td>
                    <td className="n">{fmt(r.avail)}</td>
                    <td className="n"><input type="number" min={0} inputMode="numeric" placeholder="0" value={qty[r.key] ?? ""} className={bad ? "bad" : ""}
                      aria-label={`Copies sold: ${r.group} ${r.cls}`} onChange={(e) => setQty({ ...qty, [r.key]: e.target.value })} /></td>
                    <td className="n hide-sm muted">{fmt(r.price)}</td>
                    <td className={`n ${bad ? "bad" : v ? "" : "muted"}`}>{fmt(amount(r))}</td>
                    <td className={`n hide-sm ${bad ? "bad" : "muted"}`}>{fmt(r.avail - v)}</td>
                  </tr>
                );
              }),
            ])}
          </tbody>
          <tfoot><tr>
            <td>Total</td><td className="n">{fmt(held)}</td><td className="n">{fmt(copies)}</td>
            <td className="hide-sm" /><td className="n">{fmt(total)}</td><td className="n hide-sm">{fmt(held - copies)}</td>
          </tr></tfoot>
        </table></div>
        {over && <p className="mini badtext" style={{ margin: 0 }}>{over.cls}: you hold only {fmt(over.avail)} copies.</p>}

        <div className="grid3">
          <label>Paid by<select value={method} onChange={(e) => setMethod(e.target.value)}><option value="cash">Cash</option><option value="momo">Mobile money (to business number)</option><option value="unpaid">Not paid yet</option></select></label>
          <label>Paid now (UGX)<input type="number" min={0} inputMode="numeric" disabled={method === "unpaid"} value={method === "unpaid" ? 0 : paid === "" ? String(total) : paid} onChange={(e) => setPaid(e.target.value)} /><span className="mini">The full amount, unless the school pays part</span></label>
          <label>Promised to pay by (if owing)<input name="due" type="date" /></label>
        </div>
        {method === "momo" && <label>Mobile money transaction ID<input name="momo_id" required placeholder="From the payment SMS" /></label>}
        <div className="grid2">
          <div className="field-label">Delivery note
            <div className="autonote"><b>DN-······</b><span className="mini">The app gives the number when you save. The invoice is the delivery note: print it or send it on WhatsApp, and the school signs it.</span></div></div>
          <PhotoInput id="note-photo" label="Photo of the signed delivery note or invoice (optional now)" value={photo} onChange={setPhoto} />
        </div>
        <label>Notes (optional)<textarea name="notes" placeholder="e.g. wants S.3 papers next term" /></label>
        <div className="calc">
          <div>Copies<b>{fmt(copies)}</b></div><div>Total<b>{fmt(total)}</b></div><div>Paid<b>{fmt(paidNow)}</b></div>
          <div>Owes<b style={{ color: owes > 0 ? "var(--bad)" : "var(--good)" }}>{fmt(Math.max(owes, 0))}</b></div>
        </div>
        <p className="mini" style={{ margin: 0 }}>Your location is saved with the visit. Allow location if your phone asks.</p>
        <div><button disabled={busy || !holding.length || !copies || !!over}><T>{copies ? `Save visit · ${fmt(copies)} copies` : "Save visit"}</T></button></div>
      </form>
    </section>
  );
}

/** After the school signs the invoice or delivery note, take its photo. One photo covers every class of that visit. */
function AddSignedPhoto({ id, onDone }: { id: number; onDone: () => void }) {
  const { busy, run } = useAction();
  return (
    <label className={`ghostbtn ${busy ? "busy" : ""}`} title="Photo of the invoice or delivery note signed by the school">
      Add signed photo
      <input type="file" accept="image/*" capture="environment" hidden disabled={busy} onChange={async (e) => {
        const file = e.target.files?.[0];
        e.target.value = "";
        if (!file) return;
        const ok = await run(() => api(`visits/${id}/photo`, { form: toForm({ note_photo: file }) }), "Signed photo saved");
        if (ok) onDone();
      }} />
    </label>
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

