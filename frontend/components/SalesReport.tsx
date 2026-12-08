"use client";
import { useState } from "react";
import { download } from "@/lib/api";
import { useToast } from "./ui";

const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

/** Period → query: this term (the server's term dates), this month, last month, all time, or chosen dates. */
function query(kind: string, from: string, to: string) {
  const now = new Date();
  if (kind === "month") return `from=${iso(new Date(now.getFullYear(), now.getMonth(), 1))}&to=${iso(now)}`;
  if (kind === "last") return `from=${iso(new Date(now.getFullYear(), now.getMonth() - 1, 1))}&to=${iso(new Date(now.getFullYear(), now.getMonth(), 0))}`;
  if (kind === "all") return "period=all";
  if (kind === "dates") return [from && `from=${from}`, to && `to=${to}`].filter(Boolean).join("&") || "period=all";
  return "";
}

/** Download a sales person's report (what they received, sold, collected and handed in) as PDF or Excel. */
export function SalesReportDownload({ salesId, name, compact }: { salesId?: number; name?: string; compact?: boolean }) {
  const toast = useToast();
  const [kind, setKind] = useState("term");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [busy, setBusy] = useState(false);
  const get = async (file: "pdf" | "xlsx") => {
    setBusy(true);
    const q = [query(kind, from, to), salesId ? `sales=${salesId}` : "", `file=${file}`].filter(Boolean).join("&");
    await download(`sales-report/?${q}`, `sales-report${name ? "-" + name : ""}.${file}`).catch((e) => toast(e.message));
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
