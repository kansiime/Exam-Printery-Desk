"use client";
import Link from "next/link";
import { useState } from "react";
import { Icon } from "@/components/icons";
import { fmt } from "@/lib/format";
import { useData } from "@/lib/session";

type Point = { date: string; label: string; value: number };
type Tile = { label: string; value: number; unit?: string; bad?: boolean; href?: string };
type Todo = { text: string; count: number; href: string; money?: boolean };
type Dash = {
  name: string; role: string; today: string; tagline: string; highlight: string | null; streak: number; streak_word: string;
  chart: { title: string; unit: string; points: Point[]; week: number; last_week: number; best: Point | null };
  tiles: Tile[]; todo: Todo[];
};

type Quick = { href: string; icon: string; label: string; sub: string };

/** The main jobs of each role, one tap away. */
const QUICK: Record<string, Quick[]> = {
  sales: [
    { href: "/field", icon: "route", label: "Sell to a school", sub: "Record a visit, class by class" },
    { href: "/field/copies", icon: "box", label: "My copies", sub: "Count copies from the store" },
    { href: "/debts", icon: "receipt", label: "Collect a debt", sub: "Schools that still owe" },
    { href: "/field/report", icon: "chart", label: "My report", sub: "What I sold, day by day" },
  ],
  store: [
    { href: "/store", icon: "box", label: "Count printed copies", sub: "Copies from the printer" },
    { href: "/store/issue", icon: "route", label: "Issue copies", sub: "Give copies to a sales person" },
    { href: "/store/returns", icon: "inbox", label: "Returns", sub: "Copies brought back" },
    { href: "/cash", icon: "coins", label: "Receive cash", sub: "Cash from sales people" },
    { href: "/store/report", icon: "chart", label: "My report", sub: "Counted and given out" },
  ],
  printer: [
    { href: "/print", icon: "printer", label: "Print orders", sub: "Start and finish print jobs" },
    { href: "/print/report", icon: "chart", label: "My report", sub: "What I printed, day by day" },
    { href: "/reports/weekly", icon: "chart", label: "Weekly reports", sub: "Sent every Monday" },
  ],
  boss: [
    { href: "/owner/series", icon: "printer", label: "Order printing", sub: "New term exams and orders" },
    { href: "/store/issue", icon: "route", label: "Give copies", sub: "From the store to sales people" },
    { href: "/debts", icon: "receipt", label: "Debts", sub: "Schools that owe" },
    { href: "/cash", icon: "coins", label: "Cash", sub: "Where the money is" },
    { href: "/owner/reports", icon: "chart", label: "Reports", sub: "Day by day, invoices and more" },
    { href: "/owner/fraud", icon: "shield", label: "Fraud checks", sub: "Problems to look at" },
  ],
};

export function QuickLinks({ role }: { role: string }) {
  const links = QUICK[role === "owner" || role === "manager" ? "boss" : role] ?? [];
  if (!links.length) return null;
  return (
    <nav className="quicklinks" aria-label="Quick links">
      {links.map((q) => (
        <Link key={q.href} href={q.href} className="quick">
          <span className="qi"><Icon name={q.icon} size={20} /></span>
          <span className="grow"><b>{q.label}</b><span className="mini">{q.sub}</span></span>
          <Icon name="chevron" size={16} />
        </Link>
      ))}
    </nav>
  );
}

const greeting = () => { const h = new Date().getHours(); return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening"; };
const short = (n: number) => n >= 1_000_000 ? `${(n / 1_000_000).toFixed(n >= 10_000_000 ? 0 : 1)}M` : n >= 10_000 ? `${Math.round(n / 1000)}k` : fmt(n);

/** The person's own dashboard at the top of their home screen. `extra` adds a line under the greeting (e.g. warnings). */
export function MyDashboard({ extra }: { extra?: React.ReactNode }) {
  const { data: d } = useData<Dash>("my-dashboard");
  if (!d) return <section className="mydash loading" aria-busy="true"><div className="mydash-hero"><h1>{greeting()}</h1><p className="mini">Loading your week…</p></div></section>;
  const c = d.chart;
  const change = c.last_week ? Math.round(((c.week - c.last_week) / c.last_week) * 100) : null;
  const date = new Date(d.today + "T12:00:00").toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" });
  return (
    <section className="mydash">
      <div className="mydash-hero">
        <div className="grow">
          <div className="mydash-date">{date}</div>
          <h1>{greeting()}{d.name ? `, ${d.name}` : ""}</h1>
          <p>{d.tagline}{extra ? <> {extra}</> : null}</p>
          {d.highlight && <p className="mydash-high"><Icon name="star" size={16} /> {d.highlight}</p>}
        </div>
        <div className={`streak ${d.streak ? "" : "zero"}`} title={d.streak ? `${d.streak} ${d.streak_word}` : "Record some work today to start a streak"}>
          <b>{d.streak}</b><span>{d.streak === 1 ? d.streak_word.replace("days", "day") : d.streak_word}</span>
        </div>
      </div>

      <QuickLinks role={d.role} />

      <div className="kpis">
        {d.tiles.map((t) => {
          const body = <><div className="l">{t.label}</div><div className={`v ${t.bad ? "bad" : ""}`}>{fmt(t.value)}{t.unit && <span className="u">{t.unit}</span>}</div></>;
          return t.href ? <Link key={t.label} href={t.href} className="kpi kpi-link">{body}</Link> : <div key={t.label} className="kpi">{body}</div>;
        })}
      </div>

      <div className="mydash-grid">
        <div className="panel mydash-chart">
          <div className="row" style={{ alignItems: "baseline" }}>
            <h3 className="grow" style={{ margin: 0 }}>{c.title}</h3>
            <span className="mini">{fmt(c.week)} {c.unit === "UGX" ? "UGX" : c.unit} this week{change !== null && <> · <span className={change >= 0 ? "up" : "down"}>{change >= 0 ? "▲" : "▼"} {Math.abs(change)}%</span> on last week</>}</span>
          </div>
          <Bars points={c.points} unit={c.unit} />
          {c.best && c.week > 0 && <p className="mini" style={{ margin: 0 }}>Best day: <b>{c.best.label}</b> with {fmt(c.best.value)} {c.unit}.</p>}
        </div>
        <div className="panel mydash-todo">
          <h3 style={{ margin: 0 }}>Waiting for you</h3>
          {d.todo.length ? <ul>{d.todo.map((t) => (
            <li key={t.text}><Link href={t.href}><span className={`n ${t.money ? "money" : ""}`}>{t.money ? short(t.count) : fmt(t.count)}</span><span className="grow">{t.text}</span><Icon name="chevron" size={16} /></Link></li>
          ))}</ul> : <div className="caughtup"><Icon name="check" size={22} /><span>All caught up. Nothing is waiting for you.</span></div>}
        </div>
      </div>
    </section>
  );
}

/** 7 thin bars, one per day; today is solid, other days lighter. Hover or tap a bar for its value. */
function Bars({ points, unit }: { points: Point[]; unit: string }) {
  const [hover, setHover] = useState<number | null>(null);
  const max = Math.max(1, ...points.map((p) => p.value));
  const W = 420, H = 150, top = 22, base = H - 24, gap = 14;
  const bw = (W - gap * (points.length - 1)) / points.length;
  const shown = hover ?? points.length - 1;
  return (
    <figure className="bars" aria-label={points.map((p) => `${p.label}: ${p.value} ${unit}`).join(", ")}>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" onMouseLeave={() => setHover(null)}>
        <line x1={0} x2={W} y1={base} y2={base} className="axis" />
        {points.map((p, i) => {
          const h = p.value ? Math.max(4, ((base - top) * p.value) / max) : 0;
          const x = i * (bw + gap);
          const y = base - h;
          const r = Math.min(4, bw / 2, h);
          const path = h ? `M${x},${base} V${y + r} Q${x},${y} ${x + r},${y} H${x + bw - r} Q${x + bw},${y} ${x + bw},${y + r} V${base} Z` : "";
          return (
            <g key={p.date} onMouseEnter={() => setHover(i)} onClick={() => setHover(i)}>
              <rect x={x - gap / 2} y={0} width={bw + gap} height={H} fill="transparent" />
              {h ? <path d={path} className={i === points.length - 1 ? "bar today" : i === shown ? "bar on" : "bar"} /> : <rect x={x} y={base - 2} width={bw} height={2} className="bar empty" />}
              <text x={x + bw / 2} y={H - 6} textAnchor="middle" className={`lbl ${i === shown ? "on" : ""}`}>{i === points.length - 1 ? "Today" : p.label}</text>
              {i === shown && <text x={x + bw / 2} y={Math.max(14, y - 7)} textAnchor="middle" className="val">{short(p.value)}</text>}
            </g>
          );
        })}
      </svg>
    </figure>
  );
}
