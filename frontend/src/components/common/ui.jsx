import { fdate, inr, label, num, tone } from "@/lib/format";
import { AlertTriangle, Loader2 } from "lucide-react";

export function StatusBadge({ value, testid }) {
  if (!value && value !== false) return <span className="text-slate-400">—</span>;
  return (
    <span data-testid={testid} className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium whitespace-nowrap ${tone(value)}`}>
      {label(value)}
    </span>
  );
}

export function slaOf(t) {
  if (!t.resolution_due) return null;
  const end = t.resolved_at || new Date().toISOString();
  if (end > t.resolution_due) return "breached";
  return t.resolved_at ? "met" : "on_track";
}

export function Cell({ col, row }) {
  if (col.render) return col.render(row);
  const v = row[col.key];
  switch (col.type) {
    case "inr": return <span className="whitespace-nowrap font-num">{inr(v)}</span>;
    case "num": return <span className="font-num">{num(v)}</span>;
    case "pct": return <span className="font-num">{v === undefined || v === null ? "—" : `${v}%`}</span>;
    case "date": return <span className="whitespace-nowrap">{fdate(v)}</span>;
    case "datetime": return <span className="whitespace-nowrap">{v ? new Date(v).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" }) : "—"}</span>;
    case "status": return <StatusBadge value={v} />;
    case "label": return <span>{label(v) || "—"}</span>;
    case "list": return <span>{(v || []).join(" → ") || "—"}</span>;
    case "bool": return <span>{v ? "Yes" : "No"}</span>;
    case "sla": return <StatusBadge value={slaOf(row)} />;
    case "flag": return v ? <span className="inline-flex items-center gap-1 text-yellow-700 text-xs"><AlertTriangle className="h-3.5 w-3.5" />{v === true ? "Flagged" : v}</span> : null;
    default: return <span className={col.mono ? "font-num text-[13px]" : ""}>{v === undefined || v === null || v === "" ? "—" : String(v)}</span>;
  }
}

export const isRight = (c) => ["inr", "num", "pct"].includes(c.type);

export function PageHeader({ title, subtitle, children, eyebrow }) {
  return (
    <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between fade-up">
      <div>
        {eyebrow && <p className="text-xs font-semibold uppercase tracking-[0.18em] text-yellow-700">{eyebrow}</p>}
        <h1 className="text-2xl sm:text-3xl font-bold tracking-tight text-slate-900" data-testid="page-title">{title}</h1>
        {subtitle && <p className="mt-1 text-sm text-slate-500">{subtitle}</p>}
      </div>
      {children && <div className="flex flex-wrap items-center gap-2">{children}</div>}
    </div>
  );
}

export function Panel({ title, children, action, className = "", testid }) {
  return (
    <section data-testid={testid} className={`min-w-0 rounded-xl border border-slate-200 bg-white shadow-[0_1px_0_rgba(15,23,42,0.04)] ${className}`}>
      {title && (
        <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3 sm:px-5">
          <h2 className="text-sm font-semibold uppercase tracking-wider text-slate-500">{title}</h2>
          {action}
        </div>
      )}
      {children}
    </section>
  );
}

export function Loading({ text = "Loading" }) {
  return <div className="flex items-center gap-2 p-8 text-sm text-slate-500"><Loader2 className="h-4 w-4 animate-spin" />{text}…</div>;
}

export function ErrorNote({ text }) {
  return <div data-testid="error-note" className="rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-700">{text}</div>;
}

export function Stat({ label: l, value, hint, testid, accent }) {
  return (
    <div data-testid={testid} className={`min-w-0 rounded-xl border bg-white p-4 sm:p-5 fade-up ${accent ? "border-yellow-300 ring-1 ring-yellow-100" : "border-slate-200"}`}>
      <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">{l}</p>
      <p className="mt-2 font-num text-xl sm:text-2xl font-bold tracking-tight text-slate-900">{value}</p>
      {hint && <p className="mt-1 text-xs text-slate-500">{hint}</p>}
    </div>
  );
}
