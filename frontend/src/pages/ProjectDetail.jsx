import { useState } from "react";
import { Plus, Receipt } from "lucide-react";
import { toast } from "sonner";
import { useNavigate } from "react-router-dom";
import { Button } from "@/components/ui/button";
import DataTable from "@/components/common/DataTable";
import FormDialog from "@/components/common/FormDialog";
import { PageHeader, Panel, Stat, StatusBadge } from "@/components/common/ui";
import { RESOURCES } from "@/config/resources";
import { errMsg, useApi, useFetch } from "@/lib/api";
import { compactInr, fdate, label, num } from "@/lib/format";
import { History } from "@/pages/RecordDetail";
import { ProjectMoney } from "@/components/work/WorkPanels";

const COLS = ["todo", "in_progress", "review", "done"];

export default function ProjectDetail({ rec, reload }) {
  const { api, me } = useApi();
  const nav = useNavigate();
  const tasks = useFetch(`/v1/tasks?project_id=${rec.id}&limit=200&sort=order`);
  const time = useFetch(`/v1/timesheets?project_id=${rec.id}&limit=200`);
  const [drag, setDrag] = useState(null);
  const [open, setOpen] = useState(false);
  const canTask = me.permissions.tasks?.write;
  const approved = (time.data?.items || []).filter((t) => ["approved", "billed"].includes(t.status));
  const hours = approved.reduce((a, t) => a + t.hours, 0);
  const unbilled = (time.data?.items || []).filter((t) => t.status === "approved" && t.billable && !t.invoice_id);
  const allTasks = tasks.data?.items || [];
  const done = allTasks.filter((t) => t.status === "done").length;
  const move = async (t, status) => {
    try {
      await api.patch(`/v1/tasks/${t.id}`, { status, version: t.version });
      tasks.reload();
    } catch (e) { toast.error(errMsg(e)); }
  };
  const bill = async () => {
    try {
      const r = await api.post(`/v1/projects/${rec.id}/actions/bill`, {});
      toast.success(`Draft invoice ${r.data.number} created`);
      if (me.permissions.invoices?.read) nav(`/app/invoices/${r.data.id}`);
      else { time.reload(); reload(); }
    } catch (e) { toast.error(errMsg(e)); }
  };
  return (
    <>
      <PageHeader eyebrow={`Project · ${rec.number}`} title={rec.name} subtitle={`${rec.account_name || "Internal"} · Manager ${rec.manager_name || "—"}`}>
        <StatusBadge value={rec.status} />
        {me.permissions.invoices?.write || ["admin", "operations"].includes(me.user.role) ? (
          <Button size="sm" className="bg-yellow-400 hover:bg-yellow-300 text-slate-900" onClick={bill} disabled={!unbilled.length} data-testid="project-bill-button">
            <Receipt className="mr-1.5 h-4 w-4" />Bill approved time ({unbilled.length})
          </Button>
        ) : null}
      </PageHeader>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Budget" value={compactInr(rec.budget)} testid="project-budget" />
        <Stat label="Approved hours" value={num(hours)} testid="project-hours" />
        <Stat label="Progress" value={`${allTasks.length ? Math.round((done * 100) / allTasks.length) : 0}%`} hint={`${done}/${allTasks.length} tasks done`} testid="project-progress" />
        <Stat label="Due" value={fdate(rec.end_date)} testid="project-due" />
      </div>
      <ProjectMoney rec={rec} />
      <Panel title="Task board" testid="task-board" action={canTask && <Button size="sm" variant="outline" onClick={() => setOpen(true)} data-testid="add-task-button"><Plus className="mr-1 h-4 w-4" />Task</Button>}>
        <div className="grid gap-3 p-3 sm:grid-cols-2 lg:grid-cols-4">
          {COLS.map((c) => (
            <div key={c} data-testid={`task-column-${c}`} onDragOver={(e) => e.preventDefault()} onDrop={() => drag && move(drag, c)} className="min-h-[120px] rounded-lg bg-slate-50 p-2.5">
              <p className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-500">{label(c)} · {allTasks.filter((t) => t.status === c).length}</p>
              <div className="space-y-2">
                {allTasks.filter((t) => t.status === c).map((t) => (
                  <div key={t.id} draggable={canTask} onDragStart={() => setDrag(t)} data-testid={`task-card-${t.id}`} className="rounded-md border border-slate-200 bg-white p-3 text-sm shadow-sm">
                    <p className="font-medium text-slate-800">{t.title}</p>
                    <div className="mt-2 flex items-center justify-between text-xs text-slate-500">
                      <span>{fdate(t.due_date)}</span>
                      {canTask && (
                        <select data-testid={`task-status-select-${t.id}`} value={t.status} onChange={(e) => move(t, e.target.value)} className="rounded border border-slate-200 bg-slate-50 px-1 py-0.5">
                          {COLS.map((x) => <option key={x} value={x}>{label(x)}</option>)}
                        </select>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          ))}
        </div>
      </Panel>
      <ScopeChanges rec={rec} />
      <Panel title="Time entries">
        <DataTable testid="project-timesheets-table" rows={time.data?.items} columns={RESOURCES.timesheets.columns} onRowClick={(r) => nav(`/app/timesheets/${r.id}`)} />
      </Panel>
      <History items={rec._history} />
      <FormDialog open={open} onOpenChange={setOpen} title="New task" testid="project-task" initial={{ project_id: rec.id }}
        fields={RESOURCES.tasks.fields.filter((f) => f.key !== "project_id")}
        onSubmit={async (f) => { await api.post("/v1/tasks", { ...f, project_id: rec.id }); toast.success("Task added"); tasks.reload(); reload(); }} />
    </>
  );
}

function ScopeChanges({ rec }) {
  const nav = useNavigate();
  const { api, me } = useApi();
  const [open, setOpen] = useState(false);
  const pcr = useFetch(me.permissions.project_changes?.read ? `/v1/project_changes?project_id=${rec.id}&limit=50` : null);
  if (!me.permissions.project_changes?.read) return null;
  return (
    <Panel title="Scope changes" testid="project-scope-changes" action={me.permissions.project_changes?.write && <Button size="sm" variant="outline" onClick={() => setOpen(true)} data-testid="project-scope-new">Raise change</Button>}>
      <FormDialog open={open} onOpenChange={setOpen} title="Raise scope change" testid="project-scope" fields={RESOURCES.project_changes.fields.filter((f) => f.key !== "project_id")}
        onSubmit={async (f) => { const r = await api.post("/v1/project_changes", { ...f, project_id: rec.id }); toast.success(`${r.data.number} created`); nav(`/app/project_changes/${r.data.id}`); }} />
      <DataTable testid="project-changes-table" rows={pcr.data?.items} columns={RESOURCES.project_changes.columns} onRowClick={(r) => nav(`/app/project_changes/${r.id}`)} />
      {(rec.change_log || []).map((c, i) => (
        <p key={i} className="border-t border-slate-100 px-5 py-2 text-xs text-slate-600" data-testid={`project-change-log-${i}`}>
          {c.number} {c.title}: budget {num(c.before.budget)} → {num(c.after.budget)}{c.before.end_date ? `, due ${fdate(c.before.end_date)} → ${fdate(c.after.end_date)}` : ""} · approved by {c.approved_by} {fdate(c.at)}
        </p>
      ))}
    </Panel>
  );
}
