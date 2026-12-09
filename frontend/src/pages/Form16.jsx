import { useState } from "react";
import { Printer } from "lucide-react";
import { Button } from "@/components/ui/button";
import { RefSelect } from "@/components/common/FormDialog";
import { ErrorNote, Loading, PageHeader, Panel } from "@/components/common/ui";
import { useApi, useFetch } from "@/lib/api";
import { inr } from "@/lib/format";

const fyNow = () => {
  const d = new Date();
  const y = d.getMonth() >= 3 ? d.getFullYear() : d.getFullYear() - 1;
  return `${y}-${String(y + 1).slice(2)}`;
};
const FYS = [0, 1, 2].map((i) => { const y = Number(fyNow().slice(0, 4)) - i; return `${y}-${String(y + 1).slice(2)}`; });

export default function Form16() {
  const { me } = useApi();
  const hr = ["admin", "hr"].includes(me.user.role);
  const [fy, setFy] = useState(fyNow());
  const [emp, setEmp] = useState(hr ? "" : me.employee?.id);
  const { data, error, loading } = useFetch(emp || !hr ? `/hr/form16?fy=${fy}${hr && emp ? `&employee_id=${emp}` : ""}` : null, [fy, emp]);
  const row = (l, v, tid) => <div className="flex justify-between border-b border-slate-100 py-2 text-sm"><span className="text-slate-600">{l}</span><span className="font-num font-medium" data-testid={tid}>{typeof v === "number" ? inr(v) : v}</span></div>;
  return (
    <>
      <PageHeader eyebrow="People & HR" title="Form 16" subtitle="Certificate of tax deducted at source on salary, from finalised payslips.">
        <div className="no-print flex flex-wrap gap-2">
          {hr && <div className="w-64"><RefSelect testid="form16-employee" entity="employees" value={emp} onChange={setEmp} /></div>}
          <select data-testid="form16-fy" value={fy} onChange={(e) => setFy(e.target.value)} className="rounded-md border border-slate-200 px-3 py-2 text-sm">{FYS.map((f) => <option key={f}>{f}</option>)}</select>
          <Button variant="outline" onClick={() => window.print()} disabled={!data} data-testid="form16-print"><Printer className="mr-1.5 h-4 w-4" />Print / PDF</Button>
        </div>
      </PageHeader>
      {error && <ErrorNote text={error} />}
      {hr && !emp && <p className="text-sm text-slate-500">Choose an employee.</p>}
      {loading && (emp || !hr) && !data && <Loading />}
      {data && (
        <Panel className="print-area" testid="form16-sheet">
          <div className="grid gap-4 border-b border-slate-100 p-5 sm:grid-cols-2">
            <div><p className="text-xs uppercase tracking-wider text-slate-400">Employer (deductor)</p><p className="font-semibold">{data.employer.name}</p>
              <p className="font-num text-xs text-slate-500">PAN {data.employer.pan || "—"} · TAN {data.employer.tan || (hr ? "add in Organization settings" : "—")}</p><p className="text-xs text-slate-500">{data.employer.address}</p></div>
            <div className="sm:text-right"><p className="text-xs uppercase tracking-wider text-slate-400">Employee (deductee)</p><p className="font-semibold" data-testid="form16-employee-name">{data.employee.name}</p>
              <p className="font-num text-xs text-slate-500">PAN {data.employee.pan} · {data.employee.number}</p><p className="text-xs text-slate-500">FY {data.fy} · AY {data.assessment_year} · {data.months} month{data.months === 1 ? "" : "s"} paid</p></div>
          </div>
          <div className="grid gap-6 p-5 lg:grid-cols-2">
            <div><p className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-400">Part A — TDS deducted & deposited</p>
              {data.part_a.length === 0 && <p className="text-sm text-slate-400">No finalised payroll in this year.</p>}
              {data.part_a.map((q) => row(q.quarter, q.tds, `form16-${q.quarter.slice(0, 2)}`))}</div>
            <div><p className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-400">Part B — Salary & tax computation ({data.part_b.regime})</p>
              {row("Gross salary (section 17(1))", data.part_b.gross_salary, "form16-gross")}{row("Less: standard deduction u/s 16(ia)", data.part_b.standard_deduction)}
              {row("Professional tax paid", data.part_b.professional_tax)}{row("Total taxable income", data.part_b.taxable_income, "form16-taxable")}
              {row("Tax on total income (incl. 4% cess, after 87A)", data.part_b.tax_on_income, "form16-tax")}{row("Tax deducted at source", data.part_b.tds_deducted, "form16-tds")}{data.months < 12 && <p className="pt-2 text-xs text-slate-500" data-testid="form16-partial-note">Partial year: tax shown is on salary paid so far; monthly TDS is based on projected annual income.</p>}
              {row("Employee PF contribution", data.part_b.pf_employee)}</div>
          </div>
          <p className="border-t border-slate-100 px-5 py-3 text-xs text-slate-500">System-generated summary for the employee's records. The official Form 16 Part A must still be downloaded from TRACES.</p>
        </Panel>
      )}
    </>
  );
}
