"use client";
import { useMemo, useState } from "react";
import { Icon } from "@/components/icons";

type School = { id: number; name: string; district: string };

const norm = (s: string) => s.toLowerCase().replace(/[^a-z0-9 ]/g, " ").replace(/\s+/g, " ").trim();

/**
 * Find a school by typing part of its name or district. Schools you sold to lately come first when
 * nothing is typed. With no match, one tap adds the typed name as a new school.
 * `value` is a school id as text, "__new" for a new school, or "" for none yet.
 */
export function SchoolPicker({ schools, recent = [], value, onChange }: {
  schools: School[]; recent?: string[]; value: string;
  onChange: (value: string, typedName?: string) => void;
}) {
  const [q, setQ] = useState("");
  const chosen = schools.find((s) => String(s.id) === value);
  const matches = useMemo(() => {
    const words = norm(q).split(" ").filter(Boolean);
    if (!words.length) {
      const order = recent.map((n) => schools.find((s) => s.name === n)).filter(Boolean) as School[];
      return [...new Set(order)].slice(0, 6);
    }
    return schools
      .map((s) => ({ s, hay: norm(`${s.name} ${s.district}`), name: norm(s.name) }))
      .filter((x) => words.every((w) => x.hay.includes(w)))
      .sort((a, b) => Number(b.name.startsWith(words[0])) - Number(a.name.startsWith(words[0])) || a.s.name.localeCompare(b.s.name))
      .slice(0, 8).map((x) => x.s);
  }, [q, schools, recent]);
  const exact = schools.some((s) => norm(s.name) === norm(q));

  if (chosen) {
    return (
      <div className="spick-chosen">
        <Icon name="school" size={18} />
        <span className="grow"><b>{chosen.name}</b>{chosen.district && <span className="mini"> · {chosen.district}</span>}</span>
        <button type="button" className="ghost" onClick={() => { onChange(""); setQ(""); }}>Change</button>
      </div>
    );
  }
  if (value === "__new") {
    return (
      <div className="spick-chosen new">
        <Icon name="plus" size={18} />
        <span className="grow"><b>New school</b><span className="mini"> · fill in its details below</span></span>
        <button type="button" className="ghost" onClick={() => onChange("")}>Search again</button>
      </div>
    );
  }
  return (
    <div className="spick">
      <label className="spick-search"><Icon name="search" size={16} />
        <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Type the school name or district" aria-label="Find the school" autoComplete="off" />
      </label>
      {!q.trim() && !!matches.length && <p className="mini spick-note">Your recent schools</p>}
      {!!matches.length && (
        <ul className="spick-list">
          {matches.map((s) => (
            <li key={s.id}><button type="button" onClick={() => onChange(String(s.id))}>
              <b>{s.name}</b>{s.district && <span className="mini">{s.district}</span>}
            </button></li>
          ))}
        </ul>
      )}
      {q.trim() && !matches.length && <p className="mini spick-note">No school on the list matches “{q.trim()}”.</p>}
      {(q.trim() ? !exact : !schools.length) && (
        <button type="button" className="spick-add" onClick={() => onChange("__new", q.trim())}>
          <Icon name="plus" size={14} />{q.trim() ? <>Add “{q.trim()}” as a new school</> : "Add a new school"}
        </button>
      )}
      {!q.trim() && !!schools.length && <button type="button" className="spick-add quiet" onClick={() => onChange("__new")}><Icon name="plus" size={14} />School not on the list? Add it</button>}
    </div>
  );
}
