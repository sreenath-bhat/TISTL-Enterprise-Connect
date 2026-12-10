import { useState } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import FormDialog from "@/components/common/FormDialog";
import { ErrorNote, Loading, PageHeader, Panel, StatusBadge } from "@/components/common/ui";
import { errMsg, useApi, useFetch } from "@/lib/api";
import { fdatetime, inr, label } from "@/lib/format";

export default function Approvals() {
  const { api, me, refreshApprovals } = useApi();
  const [tab, setTab] = useState("pending");
  const [reject, setReject] = useState(null);
  const { data, error, loading, reload } = useFetch(`/approvals?status=${tab}`, [tab]);
  const decide = async (a, decision, comment = "") => {
    try {
      await api.post(`/approvals/${a.id}/${decision}`, { comment });
      toast.success(decision === "approve" ? "Approved" : "Rejected");
      reload();
      refreshApprovals();
    } catch (e) { toast.error(errMsg(e)); throw e; }
  };
  const canDecide = (a) => a.can_decide ?? (a.status === "pending" && (me.user.role === "admin" || (a.approver_role === me.user.role && a.requested_by !== me.user.user_id)));
  return (
    <>
      <PageHeader eyebrow="Workflow" title="Approval inbox" subtitle="Quotes, purchase orders, expense claims, requisitions and contracts route here by your approval rules. Every decision is audit-logged." />
      <div className="flex gap-1">
        {["pending", "approved", "rejected"].map((t) => (
          <button key={t} data-testid={`approvals-tab-${t}`} onClick={() => setTab(t)}
            className={`rounded-full px-3.5 py-1.5 text-xs font-semibold ${tab === t ? "bg-slate-900 text-white" : "bg-white text-slate-600 border border-slate-200"}`}>{label(t)}</button>
        ))}
      </div>
      {error && <ErrorNote text={error} />}
      {loading && !data ? <Loading /> : (
        <div className="space-y-3">
          {data?.length === 0 && <Panel><p className="p-8 text-center text-sm text-slate-500" data-testid="approvals-empty">Nothing here. You're all caught up.</p></Panel>}
          {data?.map((a) => (
            <Panel key={a.id} testid={`approval-card-${a.record_number}`}>
              <div className="flex flex-col gap-4 p-4 sm:flex-row sm:items-center sm:justify-between sm:p-5">
                <div className="space-y-1">
                  <div className="flex items-center gap-2"><StatusBadge value={a.status} /><span className="text-xs uppercase tracking-wider text-slate-400">{label(a.entity)} · approver: {a.approver_role}{a.levels?.length > 1 && ` · level ${Math.min((a.level || 0) + 1, a.levels.length)} of ${a.levels.length}`}</span>
                    {a.escalated && <span className="rounded-full bg-red-600 px-2 py-0.5 text-[10px] font-bold uppercase text-white" data-testid={`approval-escalated-${a.record_number}`}>Escalated</span>}</div>
                  <Link to={`/app/${a.entity}/${a.record_id}`} className="block text-base font-semibold text-slate-900 hover:text-yellow-700" data-testid={`approval-link-${a.record_number}`}>{a.title}</Link>
                  <p className="text-sm text-slate-500">{a.reason} · requested by {a.requested_by_name} · {fdatetime(a.created_at)}</p>
                  {a.steps?.length > 0 && <p className="text-xs text-slate-500" data-testid={`approval-steps-${a.record_number}`}>{a.steps.map((st) => `${label(st.decision)} by ${st.by || "system"} (${st.role})${st.on_behalf ? " on behalf" : ""}`).join(" → ")}</p>}
                  {a.decided_by && <p className="text-xs text-slate-500">Decided by {a.decided_by} · {fdatetime(a.decided_at)} {a.comment && `· “${a.comment}”`}</p>}
                </div>
                <div className="flex items-center gap-3">
                  <span className="font-num text-lg font-bold text-slate-900">{inr(a.amount)}</span>
                  {canDecide(a) && (
                    <>
                      <Button size="sm" variant="outline" className="border-red-200 text-red-700 hover:bg-red-50" onClick={() => setReject(a)} data-testid={`approval-reject-${a.record_number}`}>Reject</Button>
                      <Button size="sm" className="bg-emerald-600 hover:bg-emerald-700" onClick={() => decide(a, "approve").catch(() => {})} data-testid={`approval-approve-${a.record_number}`}>Approve</Button>
                    </>
                  )}
                </div>
              </div>
            </Panel>
          ))}
        </div>
      )}
      <FormDialog open={!!reject} onOpenChange={(o) => !o && setReject(null)} title="Reject request" testid="approval-reject"
        fields={[{ key: "comment", label: "Reason for rejection", type: "textarea", required: true }]} onSubmit={(f) => decide(reject, "reject", f.comment)} />
    </>
  );
}
