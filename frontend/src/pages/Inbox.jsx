import { Link } from "react-router-dom";
import { AlertTriangle, ClipboardCheck, FileCheck2, Inbox as InboxIcon, ListTodo, Timer, Ticket, CalendarDays, Star } from "lucide-react";
import { ErrorNote, Loading, PageHeader, Panel, Stat } from "@/components/common/ui";
import { errMsg, useApi, useFetch } from "@/lib/api";
import { toast } from "sonner";
import { fdate, label } from "@/lib/format";

const ICON = { task: ListTodo, approval: ClipboardCheck, leave: CalendarDays, appraisal: Star, timesheet: Timer, ticket: Ticket, acknowledgement: FileCheck2 };

function Row({ item, i }) {
  const Icon = ICON[item.kind] || InboxIcon;
  const { api } = useApi();
  return (
    <Link to={item.link} data-testid={`inbox-item-${i}`} onClick={() => item.alert_id && api.post(`/alerts/${item.alert_id}/read`).then(() => window.dispatchEvent(new Event("alerts-changed"))).catch(() => {})}
      className="flex items-center gap-3 border-b border-slate-100 px-4 py-3 transition-colors last:border-0 hover:bg-yellow-50/60">
      <span className={`grid h-9 w-9 shrink-0 place-items-center rounded-md ${item.urgent || item.overdue ? "bg-red-50 text-red-600" : "bg-yellow-100 text-yellow-800"}`}><Icon className="h-4 w-4" /></span>
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm font-medium text-slate-900">{item.title}</p>
        <p className="truncate text-xs text-slate-500">{label(item.kind)} · {item.detail}</p>
      </div>
      {item.urgent && item.kind !== "alert" && <span className="rounded-full bg-red-600 px-2 py-0.5 text-[10px] font-bold uppercase text-white" data-testid={`inbox-item-${i}-escalated`}>Escalated</span>}
      {item.due && <span className={`whitespace-nowrap text-xs ${item.overdue ? "font-semibold text-red-600" : "text-slate-500"}`}>{item.overdue && <AlertTriangle className="mr-1 inline h-3 w-3" />}{fdate(item.due)}</span>}
    </Link>
  );
}

export default function Inbox() {
  const { data, error, reload } = useFetch("/inbox");
  const { api } = useApi();
  const toggle = async () => { try { await api.put("/me/digest", { enabled: !data.digest }); toast.success(data.digest ? "Morning email turned off" : "Morning email turned on"); reload(); } catch (e) { toast.error(errMsg(e)); } };
  if (error) return <ErrorNote text={error} />;
  if (!data) return <Loading text="Gathering your work" />;
  return (
    <>
      <PageHeader eyebrow="Workspace" title="My inbox" subtitle="Everything waiting on you — tasks, approvals, leave, timesheets, tickets and documents to acknowledge.">
        <label className="flex items-center gap-2 rounded-md border border-slate-200 bg-white px-3 py-1.5 text-sm text-slate-700">
          <input type="checkbox" className="h-4 w-4 accent-yellow-600" checked={!!data.digest} onChange={toggle} data-testid="digest-toggle" />Weekday 8 AM email digest
        </label>
      </PageHeader>
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Stat label="Waiting on you" value={data.items.length} testid="inbox-total" accent />
        <Stat label="Overdue" value={data.overdue} testid="inbox-overdue" />
        <Stat label="Approvals" value={data.counts.approval || 0} testid="inbox-approvals" />
        <Stat label="Tasks" value={data.counts.task || 0} testid="inbox-tasks" />
      </div>
      <Panel title="Action items" testid="inbox-list">
        {data.items.length ? data.items.map((it, i) => <Row key={`${it.link}-${i}`} item={it} i={i} />)
          : <p className="p-6 text-center text-sm text-slate-500" data-testid="inbox-empty">Nothing waiting on you. Nice.</p>}
      </Panel>
    </>
  );
}
