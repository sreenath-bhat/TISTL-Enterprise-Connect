import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { AlertTriangle, CalendarClock, CheckCircle2 } from "lucide-react";
import { ErrorNote, Loading, PageHeader, Panel, Stat, StatusBadge } from "@/components/common/ui";
import { errMsg, useApi, useFetch } from "@/lib/api";
import { toast } from "sonner";

function ObligationSettings({ data, reload }) {
  const { api } = useApi();
  const toggle = async (code) => {
    const off = data.disabled.includes(code) ? data.disabled.filter((c) => c !== code) : [...data.disabled, code];
    try { await api.put("/compliance/settings", { disabled: off }); toast.success("Compliance obligations updated"); reload(); } catch (e) { toast.error(errMsg(e)); }
  };
  return (
    <details className="rounded-lg border border-slate-200 bg-white p-4 text-sm" data-testid="compliance-settings">
      <summary className="cursor-pointer font-medium text-slate-800">Which filings apply to your company?</summary>
      <div className="mt-3 grid gap-2 sm:grid-cols-2">
        {Object.entries(data.obligations).map(([code, o]) => (
          <label key={code} className="flex items-center gap-2 text-slate-700">
            <input type="checkbox" className="h-4 w-4 accent-yellow-600" checked={!data.disabled.includes(code)} onChange={() => toggle(code)} data-testid={`obligation-${code}`} />
            <span><strong>{o.law}</strong> · {o.title} <span className="text-xs text-slate-400">({o.frequency}, {o.owner_role})</span></span>
          </label>
        ))}
      </div>
      <p className="mt-2 text-xs text-slate-500">Turning a filing off stops new reminders; items already created stay.</p>
    </details>
  );
}
import { fdate, inr } from "@/lib/format";

const LAWS = ["All", "GST", "TDS", "PF", "ESI"];

function Item({ it }) {
  const tone = it.status === "filed" ? "text-emerald-700" : it.overdue ? "text-red-600" : it.days_left <= 7 ? "text-yellow-700" : "text-slate-500";
  return (
    <Link to={`/app/compliance_items/${it.id}`} data-testid={`compliance-item-${it.code}-${it.period.replace(/\s+/g, "-")}`}
      className="flex items-center gap-3 border-b border-slate-100 px-4 py-3 transition-colors last:border-0 hover:bg-yellow-50/60">
      <span className="w-12 shrink-0 rounded bg-slate-900 py-1 text-center text-[10px] font-bold text-white">{it.law}</span>
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm font-medium text-slate-900">{it.title}</p>
        <p className="text-xs text-slate-500">Owner: {it.owner_role}{it.estimated_amount ? ` · estimate ${inr(it.estimated_amount)}` : ""}{it.reference ? ` · ${it.reference}` : ""}</p>
      </div>
      <div className="text-right">
        <p className={`whitespace-nowrap text-xs font-semibold ${tone}`}>
          {it.status === "filed" ? <><CheckCircle2 className="mr-1 inline h-3 w-3" />Filed {fdate(it.filed_on)}</>
            : it.overdue ? <><AlertTriangle className="mr-1 inline h-3 w-3" />{-it.days_left} days overdue</> : `Due ${fdate(it.due_date)} · ${it.days_left} d`}
        </p>
        <StatusBadge value={it.status} testid={`compliance-status-${it.code}-${it.period.replace(/\s+/g, "-")}`} />
      </div>
    </Link>
  );
}

export default function Compliance() {
  const { data, error, reload } = useFetch("/compliance/calendar");
  const { me } = useApi();
  const [law, setLaw] = useState("All");
  const months = useMemo(() => {
    const out = {};
    (data?.items || []).filter((i) => law === "All" || i.law === law).forEach((i) => { (out[i.due_date.slice(0, 7)] ||= []).push(i); });
    return Object.entries(out);
  }, [data, law]);
  if (error) return <ErrorNote text={error} />;
  if (!data) return <Loading text="Building your compliance calendar" />;
  const open = data.items.filter((i) => i.status !== "filed");
  return (
    <>
      <PageHeader eyebrow="Workspace" title="Compliance calendar" subtitle="GST, TDS, PF and ESI due dates for your company. A task and an email reminder go to the owner 7 days before each due date; mark items filed with the ARN or challan number." />
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Due in 7 days" value={open.filter((i) => !i.overdue && i.days_left <= 7).length} testid="compliance-due-soon" accent />
        <Stat label="Overdue" value={open.filter((i) => i.overdue).length} testid="compliance-overdue" />
        <Stat label="Open" value={open.length} testid="compliance-open" />
        <Stat label="Filed" value={data.items.length - open.length} testid="compliance-filed" />
      </div>
      <div className="flex flex-wrap gap-1.5" data-testid="compliance-law-filter">
        {LAWS.map((l) => (
          <button key={l} onClick={() => setLaw(l)} data-testid={`compliance-filter-${l}`}
            className={`rounded-full px-3.5 py-1.5 text-xs font-semibold ${law === l ? "bg-yellow-400 text-slate-900" : "border border-slate-200 bg-white text-slate-600 hover:bg-yellow-50"}`}>{l}</button>
        ))}
      </div>
      {!months.length && <p className="rounded-lg border border-dashed border-slate-300 p-8 text-center text-sm text-slate-500" data-testid="compliance-empty">No {law === "All" ? "" : law} items in this window.</p>}
      {me.user.role === "admin" && <ObligationSettings data={data} reload={reload} />}
      {months.map(([m, items]) => (
        <Panel key={m} title={<span className="flex items-center gap-2"><CalendarClock className="h-4 w-4 text-yellow-600" />{new Date(`${m}-01`).toLocaleDateString("en-IN", { month: "long", year: "numeric" })}</span>} testid={`compliance-month-${m}`}>
          {items.map((it) => <Item key={it.id} it={it} />)}
        </Panel>
      ))}
    </>
  );
}
