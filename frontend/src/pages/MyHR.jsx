import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { CalendarPlus, LogIn, LogOut, Upload } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import DataTable from "@/components/common/DataTable";
import FormDialog from "@/components/common/FormDialog";
import { ErrorNote, Loading, PageHeader, Panel, Stat } from "@/components/common/ui";
import PeoplePanel from "@/components/hr/PeoplePanel";
import IdCardPanel from "@/components/idcard/IdCardPanel";
import { RESOURCES } from "@/config/resources";
import { errMsg, useApi, useFetch } from "@/lib/api";
import { fdate } from "@/lib/format";
import { uploadFile } from "@/lib/files";

const today = () => new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });

export default function MyHR() {
  const { api, me } = useApi();
  const nav = useNavigate();
  const emp = useFetch(me.employee ? `/v1/employees/${me.employee.id}` : null);
  const bal = useFetch(me.employee ? "/hr/leave-balance" : null);
  const att = useFetch(me.employee ? `/v1/attendance?employee_id=${me.employee.id}&limit=10&sort=-date` : null);
  const leaves = useFetch(me.employee ? `/v1/leave_requests?employee_id=${me.employee.id}&limit=10` : null);
  const slips = useFetch(me.employee ? `/v1/payslips?employee_id=${me.employee.id}&limit=12&sort=-month` : null);
  const docs = useFetch(me.employee ? `/v1/employee_documents?employee_id=${me.employee.id}&limit=50` : null);
  const apprs = useFetch(me.employee ? `/v1/appraisals?employee_id=${me.employee.id}&limit=10` : null);
  const [dlg, setDlg] = useState(null);
  if (!me.employee) return <ErrorNote text="No employee record is linked to your email yet. Ask HR to add you as an employee." />;
  if (!emp.data) return <Loading />;
  const e = emp.data;
  const todayRec = att.data?.items?.find((a) => a.date === today());
  const clock = async (kind) => {
    try { await api.post(`/hr/attendance/${kind}`); toast.success(kind === "in" ? "Checked in" : "Checked out"); att.reload(); } catch (x) { toast.error(errMsg(x)); }
  };
  const go = (entity) => (r) => nav(`/app/${entity}/${r.id}`);
  return (
    <>
      <PageHeader eyebrow={`${e.number} · ${e.department_name || "—"}`} title={`My HR · ${e.name}`} subtitle={`${e.designation || ""} · Reports to ${e.manager_name || "—"} · Joined ${fdate(e.date_of_joining)}`}>
        {!todayRec && <Button onClick={() => clock("in")} data-testid="check-in-button"><LogIn className="mr-1.5 h-4 w-4" />Check in</Button>}
        {todayRec && !todayRec.check_out && <Button variant="outline" onClick={() => clock("out")} data-testid="check-out-button"><LogOut className="mr-1.5 h-4 w-4" />Check out ({todayRec.check_in})</Button>}
        {todayRec?.check_out && <span className="text-sm text-slate-500" data-testid="attendance-done">Today {todayRec.check_in}–{todayRec.check_out}</span>}
        <Button variant="outline" onClick={() => setDlg("leave")} data-testid="apply-leave-button"><CalendarPlus className="mr-1.5 h-4 w-4" />Apply leave</Button>
        <Button variant="outline" onClick={() => setDlg("doc")} data-testid="upload-doc-button"><Upload className="mr-1.5 h-4 w-4" />Upload document</Button>
      </PageHeader>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {["CL", "SL", "EL"].map((t) => <Stat key={t} label={`${t} balance`} value={bal.data ? bal.data[t].available : "…"} hint={bal.data ? `${bal.data[t].used} of ${bal.data[t].quota} used` : ""} testid={`leave-balance-${t}`} />)}
        <Stat label="Latest rating" value={e.rating ? `${e.rating} / 5` : "—"} hint={e.last_appraisal || "No completed appraisal"} testid="my-rating" accent />
      </div>
      <div className="grid gap-6 lg:grid-cols-2">
        <Panel title="My leave requests"><DataTable columns={RESOURCES.leave_requests.columns.slice(2)} rows={leaves.data?.items} testid="my-leaves-table" onRowClick={go("leave_requests")} /></Panel>
        <Panel title="Recent attendance"><DataTable columns={RESOURCES.attendance.columns.slice(1)} rows={att.data?.items} testid="my-attendance-table" /></Panel>
        <Panel title="My payslips"><DataTable columns={RESOURCES.payslips.columns.filter((c) => c.key !== "employee_name")} rows={slips.data?.items} testid="my-payslips-table" onRowClick={go("payslips")} /></Panel>
        <Panel title="My appraisals"><DataTable columns={RESOURCES.appraisals.columns.slice(2)} rows={apprs.data?.items} testid="my-appraisals-table" onRowClick={go("appraisals")} empty="No appraisal cycle open" /></Panel>
      </div>
      <Panel title="My documents (resume, certificates, experience & relieving letters)">
        <DataTable columns={RESOURCES.employee_documents.columns.slice(1)} rows={docs.data?.items} testid="my-documents-table" onRowClick={go("employee_documents")} empty="Upload your resume and certificates" />
      </Panel>
      <IdCardPanel emp={e} reload={emp.reload} />
      <PeoplePanel rec={e} reload={emp.reload} />
      <FormDialog open={dlg === "leave"} onOpenChange={(o) => !o && setDlg(null)} title="Apply for leave" testid="my-leave"
        fields={RESOURCES.leave_requests.fields.filter((f) => f.key !== "employee_id")}
        onSubmit={async (f) => { await api.post("/v1/leave_requests", f); toast.success("Leave request sent to your manager"); leaves.reload(); bal.reload(); }} />
      <FormDialog open={dlg === "doc"} onOpenChange={(o) => !o && setDlg(null)} title="Upload document" testid="my-doc"
        fields={[...RESOURCES.employee_documents.fields.filter((f) => f.key !== "employee_id"), { key: "file", type: "file", required: true, label: "File (max 10 MB)" }]}
        onSubmit={async ({ file, ...f }) => { const u = await uploadFile(api, file); await api.post("/v1/employee_documents", { ...f, file_id: u.file_id, filename: u.filename }); toast.success("Document uploaded"); docs.reload(); }} />
    </>
  );
}
