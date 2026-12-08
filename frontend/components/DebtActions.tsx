"use client";
import { api } from "@/lib/api";
import { fmt, today } from "@/lib/format";
import { useT } from "@/lib/i18n";
import { useAction } from "./ui";

/** Write down what a school said, with an optional promise (amount and date). */
export function DebtNoteForm({ school, onDone }: { school: number; onDone: () => void }) {
  const { busy, run } = useAction();
  return (
    <form className="panel" style={{ background: "var(--surface-2)" }} onSubmit={async (e) => {
      e.preventDefault();
      const form = e.currentTarget, f = new FormData(form);
      const ok = await run(() => api("debt-notes", { body: { school, text: f.get("text"), promised_amount: f.get("amount") || null, promised_date: f.get("date") || null } }), "Note saved");
      if (ok) { form.reset(); onDone(); }
    }}>
      <label>What did they say?<textarea name="text" required placeholder="e.g. Bursar says they will pay half on Friday after the PTA meeting" /></label>
      <div className="grid2">
        <label>Promised amount (UGX, optional)<input name="amount" type="number" min={1} inputMode="numeric" /></label>
        <label>Promised date (optional)<input name="date" type="date" min={today()} /></label>
      </div>
      <p className="mini" style={{ margin: 0 }}>With a promised date, reminders follow it, and you are told if the promise is broken.</p>
      <div><button disabled={busy}>Save note</button></div>
    </form>
  );
}

/** Money a school paid against one of its unpaid sales. Calls onDone with the new payment's id (for its receipt). */
export function PaymentForm({ sales, onDone }: { sales: { id: number; exam: string; owes: number }[]; onDone: (paymentId?: number) => void }) {
  const { busy, run } = useAction();
  const { t } = useT();
  return (
    <form className="panel" style={{ background: "var(--surface-2)" }} onSubmit={async (e) => {
      e.preventDefault();
      const form = e.currentTarget, f = new FormData(form);
      let id: number | undefined;
      const ok = await run(async () => { id = (await api<{ id: number }>("payments", { body: { visit: Number(f.get("visit")), amount: Number(f.get("amount")), method: f.get("method"), momo_id: f.get("momo_id") || "" } })).id; }, "Payment recorded");
      if (ok) { form.reset(); onDone(id); }
    }}>
      <div className="grid2">
        <label>Against<select name="visit">{sales.map((v) => <option key={v.id} value={v.id}>{v.exam} (owes {fmt(v.owes)})</option>)}</select></label>
        <label>Amount received (UGX)<input name="amount" type="number" min={1} inputMode="numeric" required /></label>
        <label>Paid by<select name="method"><option value="cash">Cash</option><option value="momo">Mobile money (to business number)</option></select></label>
        <label>Mobile money ID (if mobile money)<input name="momo_id" placeholder="From the payment SMS" /></label>
      </div>
      <div><button disabled={busy}>{t("Record payment")}</button></div>
    </form>
  );
}
