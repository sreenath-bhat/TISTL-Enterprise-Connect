import { useState } from "react";
import { CheckCircle2, Circle } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import FormDialog from "@/components/common/FormDialog";
import { Panel } from "@/components/common/ui";
import { errMsg, useApi } from "@/lib/api";
import { fdatetime, inr, label } from "@/lib/format";

const DONE = { clear: "Clearance item marked done", prepare_settlement: "Settlement calculated", approve_settlement: "Settlement approved", pay_settlement: "Payment released — exit closed" };
const OWNER = { manager: ["admin", "hr"], operations: ["admin", "operations"], finance: ["admin", "finance"], hr: ["admin", "hr"], admin: ["admin"] };

export default function ExitPanel({ rec, reload }) {
  const { api, me } = useApi();
  const [dlg, setDlg] = useState(null);
  const role = me.user.role, email = (me.user.email || "").toLowerCase(), self = email === rec.employee_email;
  const act = async (name, body = {}) => {
    try { await api.post(`/v1/employee_exits/${rec.id}/actions/${name}`, body); toast.success(DONE[name] || label(name)); reload(); } catch (e) { toast.error(errMsg(e)); throw e; }
  };
  const can = (i) => !self && (OWNER[i.owner].includes(role) || (i.owner === "manager" && email === rec.manager_email));
  const s = rec.settlement;
  const mine = (k) => [rec.prepared_by_id, rec.settlement_approved_by_id].includes(me.user.user_id) || rec[k] === me.user.user_id;
  return (
    <>
      {rec.clearance?.length > 0 && (
        <Panel title="Clearance" testid="exit-clearance">
          {rec.clearance.map((i) => (
            <div key={i.key} className="flex items-center gap-3 border-b border-slate-100 px-5 py-3 text-sm last:border-0" data-testid={`exit-item-${i.key}`}>
              {i.done ? <CheckCircle2 className="h-4 w-4 text-emerald-600" /> : <Circle className="h-4 w-4 text-slate-300" />}
              <div className="flex-1"><p className="font-medium text-slate-800">{i.label}</p>
                <p className="text-xs text-slate-500">{i.done ? `${i.by} · ${fdatetime(i.at)}${i.note ? ` · ${i.note}` : ""}` : `Owner: ${label(i.owner)}`}</p></div>
              {!i.done && rec.status === "clearance" && can(i) && (
                <Button size="sm" variant="outline" onClick={() => setDlg({ name: "clear", key: i.key, title: i.label })} data-testid={`exit-clear-${i.key}`}>Mark cleared</Button>)}
            </div>
          ))}
        </Panel>
      )}
      {["settlement_due", "settlement_prepared"].includes(rec.status) && ["admin", "hr"].includes(role) && !self && (
        <Button className="bg-yellow-400 text-slate-900 hover:bg-yellow-300" onClick={() => setDlg({ name: "prepare_settlement", title: "Prepare full & final settlement" })} data-testid="exit-prepare-settlement">
          {s ? "Recalculate settlement" : "Prepare settlement"}</Button>
      )}
      {s && (
        <Panel title="Full & final settlement" testid="exit-settlement">
          <dl className="grid grid-cols-2 gap-2 p-5 text-sm">
            {[["Salary for last month", s.salary_for_last_month], [`Leave encashment (${s.el_days_encashed} EL days)`, s.leave_encashment], [`Gratuity (${s.years_of_service} yrs)`, s.gratuity],
              ["Other earnings", s.other_earnings], [`Notice recovery (${rec.notice_shortfall_days} days short${s.notice_waived ? ", waived" : ""})`, -s.notice_recovery], ["Other deductions", -s.other_deductions]].map(([k, v]) => (
              <div key={k} className="contents"><dt className="text-slate-500">{k}</dt><dd className="text-right font-mono">{inr(v || 0)}</dd></div>))}
            <dt className="border-t pt-2 font-semibold">Net payable</dt><dd className="border-t pt-2 text-right font-mono font-semibold" data-testid="exit-net-payable">{inr(s.net_payable)}</dd>
          </dl>
          <p className="px-5 pb-3 text-xs text-slate-500" data-testid="exit-settlement-trail">Prepared by {rec.prepared_by}{rec.settlement_approved_by && ` · approved by ${rec.settlement_approved_by}`}{rec.paid_by && ` · paid by ${rec.paid_by} (${rec.payment_reference})`}</p>
          <div className="flex gap-2 px-5 pb-5">
            {rec.status === "settlement_prepared" && ["admin", "finance"].includes(role) && !mine("created_by") && !self && (
              <Button onClick={() => act("approve_settlement").catch(() => {})} data-testid="exit-approve-settlement">Approve settlement</Button>)}
            {rec.status === "settlement_approved" && ["admin", "finance"].includes(role) && !mine() && !self && (
              <Button onClick={() => setDlg({ name: "pay_settlement", title: "Release settlement payment" })} data-testid="exit-pay-settlement">Release payment</Button>)}
          </div>
        </Panel>
      )}
      {dlg && (
        <FormDialog open onOpenChange={(o) => !o && setDlg(null)} title={dlg.title} testid={`exit-${dlg.name}`}
          fields={dlg.name === "clear" ? [{ key: "note", label: "Note (optional)" }] : dlg.name === "pay_settlement" ? [{ key: "payment_reference", label: "Bank payment reference", required: true }]
            : [{ key: "other_earnings", type: "number", label: "Other earnings (₹)" }, { key: "other_deductions", type: "number", label: "Other deductions (₹)" }, { key: "waive_notice", type: "checkbox", label: "Waive notice shortfall recovery" }, { key: "notes", type: "textarea", label: "Notes" }]}
          onSubmit={async (b) => { await act(dlg.name, dlg.key ? { ...b, key: dlg.key } : b); setDlg(null); }} />
      )}
    </>
  );
}
