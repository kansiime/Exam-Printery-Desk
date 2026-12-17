"use client";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { fmt } from "@/lib/format";
import { useAction, useToast } from "./ui";

type Kind = "sale" | "payment" | "invoice";
type Info = { number: string; path: string; whatsapp_text: string; phone: string; school: string; title: string; total?: number; balance?: number; lines?: number };

function useInfo(kind: Kind, id: number) {
  const [info, setInfo] = useState<Info | null>(null);
  const { run } = useAction();
  useEffect(() => { run(async () => setInfo(await api<Info>(`receipts/${kind}/${id}`))); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [kind, id]);
  return info;
}

/** One document (invoice or receipt): WhatsApp to the school, open the PDF, or copy the message. */
function Share({ info, what }: { info: Info; what: string }) {
  const toast = useToast();
  const link = window.location.origin + info.path;
  const text = info.whatsapp_text.replace("{link}", link);
  return (
    <div className="row">
      <a className="btnlink" href={`https://wa.me/${info.phone}?text=${encodeURIComponent(text)}`} target="_blank" rel="noopener">Send {what} on WhatsApp</a>
      <a className="ghostlink" href={info.path} target="_blank" rel="noopener">Open PDF</a>
      <button type="button" className="ghost" onClick={async () => { try { await navigator.clipboard.writeText(text); toast("Message copied"); } catch { toast("Copy didn't work. Use WhatsApp or Open PDF."); } }}>Copy message</button>
    </div>
  );
}

function Doc({ kind, id, lead }: { kind: Kind; id: number; lead?: boolean }) {
  const info = useInfo(kind, id);
  if (!info) return <p className="sub">Preparing the {kind === "invoice" ? "invoice" : "receipt"}…</p>;
  const what = kind === "invoice" ? "invoice" : "receipt";
  return (
    <div className="docshare">
      <div className="mini">{info.title}</div>
      <h2 style={{ margin: "2px 0 4px" }}>{info.number}</h2>
      <p className="sub" style={{ margin: 0 }}>
        {kind === "invoice"
          ? <>{(info.lines ?? 0) > 1 ? `All ${info.lines} classes given to ${info.school} together, ` : `What ${info.school} got, `}
              total UGX {fmt(info.total ?? 0)}{info.balance ? <>, <b>UGX {fmt(info.balance)} to pay</b></> : ", fully paid"}.</>
          : lead ? `Send it to ${info.school} now so they have a record of what they got, paid and still owe.` : `Proof of what ${info.school} paid.`}
      </p>
      <Share info={info} what={what} />
    </div>
  );
}

/** After a sale: the school's invoice and receipt. After a payment: its receipt. */
export function ReceiptDialog({ kind, id, onClose, both = true }: { kind: Kind; id: number; onClose: () => void; both?: boolean }) {
  const first = useInfo(kind === "payment" ? "payment" : "sale", id);
  return (
    <div className="guide-backdrop" role="dialog" aria-modal="true" aria-label={kind === "invoice" ? "Invoice" : "Receipt"}>
      <div className="guide">
        {kind === "payment" ? <Doc kind="payment" id={id} lead />
          : kind === "sale" && !both ? <Doc kind="sale" id={id} lead />
          : <>
            <Doc kind="invoice" id={id} />
            {kind === "sale" && <Doc kind="sale" id={id} />}
          </>}
        {first && !first.phone && <p className="mini" style={{ margin: 0 }}>No phone number saved for this school, so WhatsApp asks you to choose the contact.</p>}
        <div className="row"><span className="grow" /><button type="button" onClick={onClose}>Done</button></div>
      </div>
    </div>
  );
}

/** A small "Receipt" or "Invoice" button that opens the dialog. */
export function ReceiptButton({ kind, id, label }: { kind: Kind; id: number; label?: string }) {
  const [open, setOpen] = useState(false);
  return <>
    <button type="button" className="ghost" onClick={() => setOpen(true)}>{label ?? (kind === "invoice" ? "Invoice" : "Receipt")}</button>
    {open && <ReceiptDialog kind={kind} id={id} both={false} onClose={() => setOpen(false)} />}
  </>;
}
