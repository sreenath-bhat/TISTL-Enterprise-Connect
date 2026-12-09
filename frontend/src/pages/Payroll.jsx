import { useNavigate } from "react-router-dom";
import { Download, Printer } from "lucide-react";
import { toast } from "sonner";
import { errMsg } from "@/lib/api";
import { Button } from "@/components/ui/button";
import ActionBar from "@/components/common/ActionBar";
import DataTable from "@/components/common/DataTable";
import { PageHeader, Panel, Stat, StatusBadge } from "@/components/common/ui";
import { RESOURCES } from "@/config/resources";
import { useApi, useFetch } from "@/lib/api";
import { compactInr, inr } from "@/lib/format";
import { History } from "@/pages/RecordDetail";

const COLS = [{ key: "employee_code", label: "Code", mono: true }, { key: "employee_name", label: "Employee" }, { key: "gross", type: "inr" },
  { key: "lop_days", label: "LOP days", type: "num" }, { key: "pf", label: "PF", type: "inr" }, { key: "esi", label: "ESI", type: "inr" },
  { key: "professional_tax", label: "PT", type: "inr" }, { key: "tds", label: "TDS", type: "inr" }, { key: "net_pay", label: "Net pay", type: "inr" }];

export function PayrollRun({ rec, reload }) {
  const nav = useNavigate();
  const { api, me } = useApi();
  const slips = useFetch(`/hr/payroll/${rec.id}/payslips`, [rec.version]);
  return (
    <>
      <PageHeader eyebrow={`Payroll · ${rec.number}`} title={`Payroll for ${rec.month}`} subtitle="Basic 50% · HRA 20% · Special allowance · PF 12% (basic capped ₹15,000) · ESI 0.75% (gross ≤ ₹21,000) · PT ₹200 (gross ≥ ₹25,000) · TDS new regime">
        <StatusBadge value={rec.status} testid="payroll-status" />
        <ActionBar entity="payroll_runs" record={rec} actions={RESOURCES.payroll_runs.actions} onDone={reload} />
        {rec.status === "finalized" && ["admin", "hr"].includes(me.user.role) && <div className="flex flex-nowrap gap-2" data-testid="payroll-exports">{[["pf-ecr", "PF ECR file", `PF_ECR_${rec.month}.txt`], ["esi-challan", "ESI challan", `ESI_Challan_${rec.month}.csv`]].map(([k, l, fn]) => (
          <Button key={k} size="sm" variant="outline" data-testid={`export-${k}`} onClick={async () => {
            try { const r = await api.get(`/hr/payroll/${rec.id}/${k}`, { responseType: "blob" }); const u = URL.createObjectURL(r.data); const a = document.createElement("a"); a.href = u; a.download = fn; a.click(); URL.revokeObjectURL(u); }
            catch (e) { toast.error(errMsg(e)); }
          }}><Download className="mr-1.5 h-4 w-4" />{l}</Button>
        ))}</div>}
      </PageHeader>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Employees" value={rec.employees} testid="payroll-employees" />
        <Stat label="Gross" value={compactInr(rec.gross)} testid="payroll-gross" />
        <Stat label="Deductions" value={compactInr(rec.deductions)} testid="payroll-deductions" />
        <Stat label="Net payable" value={compactInr(rec.net)} testid="payroll-net" accent />
      </div>
      <Panel title="Payslips">
        <DataTable columns={COLS} rows={slips.data} loading={slips.loading} testid="payslips-table" onRowClick={(r) => nav(`/app/payslips/${r.id}`)} />
      </Panel>
      <History items={rec._history} />
    </>
  );
}

export function PayslipView({ slip }) {
  const { me } = useApi();
  const row = (l, v, tid) => <div className="flex justify-between py-1.5 text-sm"><span className="text-slate-600">{l}</span><span className="font-num" data-testid={tid}>{inr(v)}</span></div>;
  return (
    <>
      <PageHeader eyebrow="Payslip" title={`${slip.employee_name} · ${slip.month}`}>
        <StatusBadge value={slip.status} />
        <Button variant="outline" size="sm" className="no-print" onClick={() => window.print()} data-testid="payslip-print"><Printer className="mr-1.5 h-4 w-4" />Print / PDF</Button>
      </PageHeader>
      <Panel className="print-area" testid="payslip-sheet">
        <div className="grid gap-4 border-b border-slate-100 p-5 sm:grid-cols-2">
          <div><p className="font-semibold text-slate-900">{me.organization?.name}</p><p className="text-xs text-slate-500">{me.organization?.address}</p></div>
          <div className="space-y-0.5 text-sm sm:text-right">
            <p>{slip.employee_code} · {slip.designation}</p><p className="text-slate-500">{slip.department_name}</p>
            <p className="font-num text-xs text-slate-500">PAN {slip.pan} · UAN {slip.uan} · {slip.bank_account}</p>
            <p className="text-xs text-slate-500">Paid days {slip.days_in_month - slip.lop_days} / {slip.days_in_month}</p>
          </div>
        </div>
        <div className="grid gap-6 p-5 sm:grid-cols-2">
          <div><p className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-400">Earnings</p>
            {row("Basic", slip.basic, "slip-basic")}{row("HRA", slip.hra, "slip-hra")}{row("Special allowance", slip.special_allowance, "slip-special")}
            <div className="border-t border-slate-200 pt-1">{row("Gross earnings", slip.gross, "slip-gross")}</div></div>
          <div><p className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-400">Deductions</p>
            {row("Provident fund (12%)", slip.pf, "slip-pf")}{row("ESI (0.75%)", slip.esi, "slip-esi")}{row("Professional tax", slip.professional_tax, "slip-pt")}{row("Income tax (TDS)", slip.tds, "slip-tds")}
            <div className="border-t border-slate-200 pt-1">{row("Total deductions", slip.total_deductions, "slip-deductions")}</div></div>
        </div>
        <div className="flex items-center justify-between border-t border-slate-200 bg-yellow-50 px-5 py-4">
          <span className="text-sm font-semibold uppercase tracking-wider text-slate-700">Net pay</span>
          <span className="font-num text-2xl font-bold text-slate-900" data-testid="slip-net">{inr(slip.net_pay)}</span>
        </div>
      </Panel>
    </>
  );
}
