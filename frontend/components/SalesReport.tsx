"use client";
import { useState } from "react";
import { download } from "@/lib/api";
import { useToast } from "./ui";

const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

/** Period → query: this term (the server's term dates), this month, last month, all time, or chosen dates. */
export function query(kind: string, from: string, to: string) {
  const now = new Date();
  if (kind === "today") return `from=${iso(now)}&to=${iso(now)}`;
  if (kind === "week") { const d = new Date(now); d.setDate(d.getDate() - ((d.getDay() + 6) % 7)); return `from=${iso(d)}&to=${iso(now)}`; }
  if (kind === "month") return `from=${iso(new Date(now.getFullYear(), now.getMonth(), 1))}&to=${iso(now)}`;
  if (kind === "last") return `from=${iso(new Date(now.getFullYear(), now.getMonth() - 1, 1))}&to=${iso(new Date(now.getFullYear(), now.getMonth(), 0))}`;
  if (kind === "all") return "period=all";
  if (kind === "dates") return [from && `from=${from}`, to && `to=${to}`].filter(Boolean).join("&") || "period=all";
  return "";
}

/** Download a sales person's report (what they received, sold, collected and handed in) as PDF or Excel. */
export function SalesReportDownload({ salesId, name, compact }: { salesId?: number; name?: string; compact?: boolean }) {
  return <PeriodReport endpoint="sales-report" who={salesId ? `sales=${salesId}` : ""} file={`sales-report${name ? "-" + name : ""}`} compact={compact} />;
}

/** Download a store keeper's report (counted, issued, returned, cash) as PDF or Excel. */
export function StoreReportDownload({ storeId, name, compact }: { storeId?: number; name?: string; compact?: boolean }) {
  return <PeriodReport endpoint="store-report" who={storeId ? `store=${storeId}` : ""} file={`store-report${name ? "-" + name : ""}`} compact={compact} />;
}

/** Download a printer's report (print jobs, meter readings, extra pages, paper, meter gaps) as PDF or Excel. */
export function PrinterReportDownload({ printerId, name, compact }: { printerId?: number; name?: string; compact?: boolean }) {
  return <PeriodReport endpoint="printer-report" who={printerId ? `printer=${printerId}` : ""} file={`printer-report${name ? "-" + name : ""}`} compact={compact} />;
}

/** Download a manager's report (the branch, its staff and problems, and what the manager did) as PDF or Excel. */
export function ManagerReportDownload({ managerId, name, compact }: { managerId?: number; name?: string; compact?: boolean }) {
  return <PeriodReport endpoint="manager-report" who={managerId ? `manager=${managerId}` : ""} file={`manager-report${name ? "-" + name : ""}`} compact={compact} />;
}

function PeriodReport({ endpoint, who, file: fileName, compact }: { endpoint: string; who: string; file: string; compact?: boolean }) {
  const toast = useToast();
  const [kind, setKind] = useState("term");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [busy, setBusy] = useState(false);
  const get = async (file: "pdf" | "xlsx") => {
    setBusy(true);
    const q = [query(kind, from, to), who, `file=${file}`].filter(Boolean).join("&");
    await download(`${endpoint}/?${q}`, `${fileName}.${file}`).catch((e) => toast(e.message));
    setBusy(false);
  };
  return (
    <div className={compact ? "row" : ""}>
      <div className="row">
        <label className="grow" style={{ margin: 0 }}>{compact ? "" : "Period"}
          <select value={kind} onChange={(e) => setKind(e.target.value)}>
            <option value="term">This term</option>
            <option value="month">This month</option>
            <option value="last">Last month</option>
            <option value="all">All time</option>
            <option value="dates">Choose dates</option>
          </select>
        </label>
        {kind === "dates" && <>
          <label style={{ margin: 0 }}>From<input type="date" value={from} onChange={(e) => setFrom(e.target.value)} /></label>
          <label style={{ margin: 0 }}>To<input type="date" value={to} onChange={(e) => setTo(e.target.value)} /></label>
        </>}
        <button type="button" disabled={busy} onClick={() => get("pdf")}>Download PDF</button>
        <button type="button" className="ghost" disabled={busy} onClick={() => get("xlsx")}>Excel</button>
      </div>
    </div>
  );
}
