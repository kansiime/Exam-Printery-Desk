"use client";
import { useEffect, useRef, useState } from "react";
import { Icon } from "@/components/icons";
import { fmt } from "@/lib/format";

/** School classes, Baby to P.7, as the backend names them. */
export const CLASS_LIST: [string, string][] = [
  ["B", "Baby"], ["M", "Middle"], ["T", "Top"], ["P1", "P.1"], ["P2", "P.2"], ["P3", "P.3"],
  ["P4", "P.4"], ["P5", "P.5"], ["P6", "P.6"], ["P7", "P.7"],
];
export type Split = Record<string, number>;

export const splitTotal = (s: Split) => Object.values(s).reduce((a, n) => a + (n || 0), 0);
/** Only the classes filled in, or undefined when none were. */
export const splitBody = (s: Split): Split | undefined => {
  const kept = Object.fromEntries(Object.entries(s).filter(([, n]) => n > 0));
  return Object.keys(kept).length ? kept : undefined;
};
/** For forms sent as multipart (with photos): a JSON string, or "" which is left out. */
export const splitForm = (s: Split) => { const b = splitBody(s); return b ? JSON.stringify(b) : ""; };

/**
 * Optional numbers by class. Closed, it is one small button; nothing is required.
 * When filled, the total is the sum: pass `totalName` to fill an ordinary (uncontrolled) number box in the
 * same form, or read `splitTotal` yourself for a controlled one.
 */
export function ClassSplit({ value, onChange, totalName, what = "copies" }: {
  value: Split; onChange: (s: Split) => void; totalName?: string; what?: string;
}) {
  const filled = splitTotal(value) > 0;
  const [open, setOpen] = useState(filled);
  const ref = useRef<HTMLDivElement>(null);
  const total = splitTotal(value);
  useEffect(() => { if (filled) setOpen(true); }, [filled]);
  useEffect(() => {
    if (!totalName || !total) return;
    const box = ref.current?.closest("form")?.querySelector<HTMLInputElement>(`input[name="${totalName}"]`);
    if (box) box.value = String(total);
  }, [total, totalName]);

  return (
    <div className="csplit" ref={ref}>
      {!open ? (
        <button type="button" className="csplit-open" onClick={() => setOpen(true)}>
          <Icon name="plus" size={14} />Split by class, Baby to P.7 <span className="mini">(optional)</span>
        </button>
      ) : (
        <fieldset className="csplit-box">
          <legend>By class <span className="mini">(optional)</span></legend>
          <div className="csplit-grid">
            {CLASS_LIST.map(([code, label]) => (
              <label key={code} className={value[code] ? "on" : ""}>
                <span>{label}</span>
                <input type="number" min={0} inputMode="numeric" value={value[code] || ""} placeholder="0" aria-label={`${label} ${what}`}
                  onChange={(e) => onChange({ ...value, [code]: Math.max(0, Number(e.target.value) || 0) })} />
              </label>
            ))}
          </div>
          <div className="csplit-foot">
            <span className="mini">{total ? <>Total <b>{fmt(total)}</b> {what}</> : "Fill in only the classes you know, or leave it empty."}</span>
            <button type="button" className="ghost" onClick={() => { onChange({}); setOpen(false); }}>{total ? "Clear" : "Close"}</button>
          </div>
        </fieldset>
      )}
    </div>
  );
}
