import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ArrowLeft, FileDown, Pencil } from "lucide-react";
import { openFile } from "@/lib/files";
import PeoplePanel from "@/components/hr/PeoplePanel";
import { AssetPanel, DocumentPanel, TaskPanel } from "@/components/work/WorkPanels";
import FieldVisitPanel from "@/components/field/FieldVisitPanel";
import VendorPanel from "@/components/vendor/VendorPanel";
import ExitPanel from "@/components/hr/ExitPanel";
import WorkOrderPanel from "@/components/facilities/WorkOrderPanel";
import IdCardPanel, { IdCardRecord } from "@/components/idcard/IdCardPanel";
import { PayrollRun, PayslipView } from "@/pages/Payroll";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import ActionBar from "@/components/common/ActionBar";
import DataTable from "@/components/common/DataTable";
import FormDialog from "@/components/common/FormDialog";
import { Cell, ErrorNote, Loading, PageHeader, Panel, StatusBadge } from "@/components/common/ui";
import { DOC_ENTITIES, RESOURCES } from "@/config/resources";
import { useApi, useFetch } from "@/lib/api";
import { fdate, fdatetime, inr, label } from "@/lib/format";
import DocView from "@/pages/DocView";
import ProjectDetail from "@/pages/ProjectDetail";
import TicketDetail from "@/pages/TicketDetail";

const HIDDEN = new Set(["token", "photo_file_id", "signature_file_id", "created_by_name", "id", "tenant_id", "_history", "version", "created_by", "updated_by", "lines", "thread", "title", "name", "subject", "status"]);
const REF_LINKS = { account_id: "accounts", deal_id: "deals", project_id: "projects", invoice_id: "invoices", contact_id: "contacts", sales_order_id: "sales_orders", vendor_id: "vendors", lead_id: "leads", bill_id: "bills" };

export function History({ items }) {
  if (!items?.length) return null;
  return (
    <Panel title="Audit history" testid="audit-history">
      <ol className="divide-y divide-slate-100">
        {items.map((h, i) => (
          <li key={i} className="flex items-center justify-between gap-3 px-4 py-2.5 text-sm sm:px-5">
            <span><span className="font-medium text-slate-800">{h.actor || "System"}</span> <span className="text-slate-500">{label(h.action)}</span> {h.detail && <span className="font-num text-xs text-slate-400">{h.detail}</span>}</span>
            <span className="whitespace-nowrap text-xs text-slate-400">{fdatetime(h.at)}</span>
          </li>
        ))}
      </ol>
    </Panel>
  );
}

function Related({ rel, id }) {
  const nav = useNavigate();
  const { me } = useApi();
  const cfg = RESOURCES[rel.entity];
  const { data } = useFetch(me.permissions[rel.entity]?.read ? `/v1/${rel.entity}?${rel.filter}=${id}&limit=20` : null);
  if (!data?.items?.length) return null;
  return (
    <Panel title={cfg.title} testid={`related-${rel.entity}`}>
      <DataTable columns={cfg.columns.slice(0, 5)} rows={data.items} testid={`related-${rel.entity}-table`} onRowClick={(r) => nav(`/app/${rel.entity}/${r.id}`)} />
    </Panel>
  );
}

function FieldGrid({ rec }) {
  const entries = Object.entries(rec).filter(([k, v]) => !HIDDEN.has(k) && !k.endsWith("_id") && v !== null && v !== "" && typeof v !== "object");
  return (
    <dl className="grid gap-x-6 gap-y-4 p-4 sm:grid-cols-2 sm:p-5 lg:grid-cols-3">
      {entries.map(([k, v]) => (
        <div key={k}>
          <dt className="text-xs font-medium uppercase tracking-wider text-slate-400">{label(k)}</dt>
          <dd className="mt-1 text-sm text-slate-800" data-testid={`field-${k}`}>
            {/amount|value|total|budget|price|cost|balance|debit|credit|applied|refund|limit|adjusted|ctc/.test(k) && typeof v === "number" ? <span className="font-num">{inr(v)}</span>
              : k === "labour_rate" && typeof v === "number" ? inr(v) : /_rate$|_pct$/.test(k) && typeof v === "number" ? `${v}%` : k === "scan_confidence" ? `${Math.round(v * 100)}%`
              : typeof v === "boolean" ? (v ? "Yes" : "No") : /_at$|_start$|_end$/.test(k) && /T\d{2}:\d{2}:\d{2}/.test(String(v)) ? fdatetime(v) : /_at$/.test(k) ? fdatetime(v) : /^\d{4}-\d{2}-\d{2}$/.test(String(v)) ? fdate(v) : String(v)}
          </dd>
        </div>
      ))}
      {Object.entries(REF_LINKS).filter(([k]) => rec[k]).map(([k, e]) => (
        <div key={k}>
          <dt className="text-xs font-medium uppercase tracking-wider text-slate-400">{label(k.replace("_id", ""))}</dt>
          <dd className="mt-1 text-sm"><Link className="text-yellow-700 underline-offset-2 hover:underline" data-testid={`link-${k}`} to={`/app/${e}/${rec[k]}`}>Open {label(e).replace(/s$/, "")}</Link></dd>
        </div>
      ))}
    </dl>
  );
}

function GenericDetail({ entity, rec, reload }) {
  const cfg = RESOURCES[entity];
  const { api, me } = useApi();
  const [edit, setEdit] = useState(false);
  const locked = ["converted", "posted", "won", "lost"].includes(rec.status) || rec.stage?.startsWith("closed") || (cfg.editable && !cfg.editable.includes(rec.status));
  return (
    <>
      <PageHeader eyebrow={`${cfg.singular}${rec.number ? ` · ${rec.number}` : ""}`} title={rec.name || rec.title || rec.subject || rec.memo || rec.number || rec.sku}>
        <StatusBadge value={rec.stage || rec.status} testid="record-status" />
        <ActionBar entity={entity} record={rec} actions={cfg.actions} onDone={reload} />
        {rec.file_id && cfg.panel !== "document" && <Button variant="outline" size="sm" onClick={() => openFile(api, rec.file_id)} data-testid="download-file-button"><FileDown className="mr-1.5 h-4 w-4" />Open {rec.filename || "file"}</Button>}
        {me.permissions[entity]?.write && cfg.fields && !locked && (["admin", "hr"].includes(me.user.role) || cfg.module !== "hr" || entity === "leave_requests" || entity === "appraisals") && (
          <Button variant="outline" size="sm" onClick={() => setEdit(true)} data-testid="edit-record-button"><Pencil className="mr-1.5 h-4 w-4" />Edit</Button>
        )}
      </PageHeader>
      {entity === "expense_claims" && rec.fraud_flags?.length > 0 && (
        <div className="rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-900" data-testid="duplicate-claim-warning">
          <p className="font-semibold">Possible duplicate claim</p>
          {rec.fraud_flags.map((f) => <p key={f}>• {f}</p>)}
          {rec.duplicate_explanation && <p className="mt-1 italic">Employee's explanation: “{rec.duplicate_explanation}”</p>}
        </div>
      )}
      {entity === "expense_claims" && rec.scanned && rec.status === "draft" && (
        <div className="rounded-lg border border-yellow-300 bg-yellow-50 p-4 text-sm text-yellow-900" data-testid="scanned-claim-hint">
          These details were read from your receipt photo{rec.scan_confidence ? ` (${Math.round(rec.scan_confidence * 100)}% confident)` : ""}. Check the amount, date and category — use Edit to correct anything — then submit for approval.
        </div>
      )}
      {cfg.panel === "visit" && <FieldVisitPanel rec={rec} reload={reload} />}
      {cfg.panel === "idcard" && <IdCardRecord rec={rec} />}
      {cfg.panel === "vendor" && <VendorPanel rec={rec} reload={reload} />}
      {cfg.panel === "exit" && <ExitPanel rec={rec} reload={reload} />}
      {cfg.panel === "workorder" && <WorkOrderPanel key={rec.version} rec={rec} reload={reload} />}
      <Panel title="Details"><FieldGrid rec={rec} /></Panel>
      {Array.isArray(rec.lines) && rec.lines.length > 0 && (
        <Panel title="Lines">
          <DataTable testid="journal-lines-table" rows={rec.lines} columns={[{ key: "account_code", label: "Code", mono: true }, { key: "account_name", label: "Account" }, { key: "debit", type: "inr" }, { key: "credit", type: "inr" }]} />
        </Panel>
      )}
      {entity === "employees" && <IdCardPanel emp={rec} reload={reload} />}
      {entity === "employees" && <PeoplePanel rec={rec} reload={reload} />}
      {cfg.panel === "task" && <TaskPanel rec={rec} reload={reload} />}
      {cfg.panel === "document" && <DocumentPanel rec={rec} reload={reload} />}
      {cfg.panel === "asset" && <AssetPanel rec={rec} />}
      {(cfg.related || []).map((r) => <Related key={r.entity} rel={r} id={rec.id} />)}
      <History items={rec._history} />
      {cfg.fields && (
        <FormDialog open={edit} onOpenChange={setEdit} title={`Edit ${cfg.singular.toLowerCase()}`} fields={cfg.fields} initial={rec} testid={`edit-${entity}`}
          onSubmit={async (form) => { await api.patch(`/v1/${entity}/${rec.id}`, { ...Object.fromEntries(cfg.fields.map((f) => [f.key, form[f.key]])), version: rec.version }); toast.success("Saved"); reload(); }} />
      )}
    </>
  );
}

export default function RecordDetail() {
  const { entity, id } = useParams();
  const { data, error, loading, reload } = useFetch(`/v1/${entity}/${id}`, [entity, id]);
  if (error) return <ErrorNote text={error} />;
  if (loading && !data) return <Loading />;
  if (!data) return null;
  const back = <Link to={`/app/${entity}`} className="no-print inline-flex items-center gap-1 text-sm text-slate-500 hover:text-slate-900" data-testid="back-link"><ArrowLeft className="h-4 w-4" />{RESOURCES[entity]?.title}</Link>;
  let body;
  if (DOC_ENTITIES.includes(entity)) body = <DocView entity={entity} rec={data} reload={reload} />;
  else if (entity === "tickets") body = <TicketDetail rec={data} reload={reload} />;
  else if (entity === "projects") body = <ProjectDetail rec={data} reload={reload} />;
  else if (entity === "payroll_runs") body = <PayrollRun rec={data} reload={reload} />;
  else if (entity === "payslips") body = <PayslipView slip={data} />;
  else body = <GenericDetail entity={entity} rec={data} reload={reload} />;
  return <>{back}{body}</>;
}

export { Cell };
