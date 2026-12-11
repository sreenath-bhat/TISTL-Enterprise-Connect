import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { Download, KanbanSquare, Plus, Search } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import DataTable from "@/components/common/DataTable";
import FormDialog from "@/components/common/FormDialog";
import JournalForm from "@/components/finance/JournalForm";
import { ErrorNote, PageHeader, Panel } from "@/components/common/ui";
import { RESOURCES } from "@/config/resources";
import { useApi, useFetch } from "@/lib/api";
import { download, label, toCsv } from "@/lib/format";
import { uploadFile } from "@/lib/files";
import { ScanReceiptButton } from "@/components/work/WorkPanels";

const PAGE = 25;

export default function ResourceList({ entityOverride }) {
  const params = useParams();
  const entity = entityOverride || params.entity;
  const cfg = RESOURCES[entity];
  const nav = useNavigate();
  const { api, me } = useApi();
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const [page, setPage] = useState(0);
  const [open, setOpen] = useState(false);
  const [sort, setSort] = useState("");
  const [filters, setFilters] = useState({});
  const [range, setRange] = useState({ from: "", to: "" });
  const dateCol = cfg?.columns.find((c) => c.type === "date" || c.type === "datetime")?.key || "created_at";
  const extra = [sort && `sort=${sort}`, ...Object.entries(filters).filter(([, v]) => v !== "").map(([k, v]) => `f_${k}=${encodeURIComponent(v)}`),
    range.from && `date_from=${range.from}`, range.to && `date_to=${range.to}`, (range.from || range.to) && `date_field=${dateCol}`].filter(Boolean).join("&");
  const path = cfg ? `/v1/${entity}?limit=${PAGE}&skip=${page * PAGE}${q ? `&q=${encodeURIComponent(q)}` : ""}${status ? `&status=${status}` : ""}${extra ? `&${extra}` : ""}` : null;
  const selects = (cfg?.fields || []).filter((f) => f.type === "select" && f.options?.length && f.key !== "status").slice(0, 4);
  const active = Object.values(filters).some((v) => v !== "") || range.from || range.to;
  const { data, error, loading, reload } = useFetch(path, [entity]);
  if (!cfg) return <ErrorNote text="Unknown module" />;
  const perm = me.permissions[entity] || {};
  if (!perm.read) return <ErrorNote text="You don't have access to this module." />;

  const create = () => {
    if (cfg.doc) return nav(`/app/${entity}/new`);
    setOpen(true);
  };
  const exportCsv = () => {
    const cols = cfg.columns.map((c) => c.key);
    download(`${entity}.csv`, toCsv(cols, data?.items || []));
    api.post(`/reports/${entity}/export-log`, { format: "csv", rows: data?.items?.length || 0 }).catch(() => {});
  };
  const pages = Math.max(1, Math.ceil((data?.total || 0) / PAGE));
  return (
    <>
      <PageHeader title={cfg.title} eyebrow={label(cfg.module === "crm" ? "CRM & Sales" : cfg.module)} subtitle={`${data?.total ?? "…"} records`}>
        {entity === "deals" && <Button variant="outline" asChild data-testid="deals-board-link"><Link to="/app/deals/board"><KanbanSquare className="mr-1.5 h-4 w-4" />Pipeline board</Link></Button>}
        {entity === "expense_claims" && perm.create && <ScanReceiptButton />}
        <Button variant="outline" onClick={exportCsv} data-testid="export-csv-button"><Download className="mr-1.5 h-4 w-4" />CSV</Button>
        {perm.write && perm.create && !cfg.noCreate && (
          <Button onClick={create} className="bg-yellow-400 text-slate-900 hover:bg-yellow-300" data-testid={`create-${entity}-button`}><Plus className="mr-1.5 h-4 w-4" />New {cfg.singular.toLowerCase()}</Button>
        )}
      </PageHeader>
      <Panel>
        <div className="flex flex-col gap-3 border-b border-slate-100 p-3 sm:flex-row sm:items-center sm:justify-between sm:px-4">
          <div className="flex gap-1 overflow-x-auto scroll-thin">
            {["", ...(cfg.statuses || [])].map((s) => (
              <button key={s || "all"} data-testid={`status-filter-${s || "all"}`} onClick={() => { setStatus(s); setPage(0); }}
                className={`whitespace-nowrap rounded-full px-3 py-1 text-xs font-medium transition-colors ${status === s ? "bg-slate-900 text-white" : "text-slate-600 hover:bg-slate-100"}`}>
                {s ? label(s) : "All"}
              </button>
            ))}
          </div>
          <label className="relative block sm:w-72">
            <Search className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
            <input data-testid="list-search-input" value={q} onChange={(e) => { setQ(e.target.value); setPage(0); }} placeholder={`Search ${cfg.title.toLowerCase()}`}
              className="w-full rounded-md border border-slate-200 py-2 pl-9 pr-3 text-sm outline-none focus:border-yellow-500" />
          </label>
        </div>
        <div className="flex flex-wrap items-center gap-2 border-b border-slate-100 px-3 py-2 text-xs sm:px-4" data-testid="list-filters">
          {selects.map((f) => (
            <select key={f.key} value={filters[f.key] || ""} onChange={(e) => { setFilters({ ...filters, [f.key]: e.target.value }); setPage(0); }} data-testid={`filter-${f.key}`}
              className="h-8 rounded-md border border-slate-200 bg-white px-2 text-xs">
              <option value="">{f.label || label(f.key)}: all</option>
              {f.options.filter(Boolean).map((o) => <option key={o} value={o}>{f.label || label(f.key)}: {label(String(o))}</option>)}
            </select>
          ))}
          <span className="ml-1 text-slate-400">{label(dateCol)}</span>
          <input type="date" value={range.from} onChange={(e) => { setRange({ ...range, from: e.target.value }); setPage(0); }} className="h-8 rounded-md border border-slate-200 px-2" data-testid="filter-date-from" />
          <span className="text-slate-400">to</span>
          <input type="date" value={range.to} onChange={(e) => { setRange({ ...range, to: e.target.value }); setPage(0); }} className="h-8 rounded-md border border-slate-200 px-2" data-testid="filter-date-to" />
          {active && <button type="button" onClick={() => { setFilters({}); setRange({ from: "", to: "" }); setPage(0); }} className="font-semibold text-yellow-700 hover:underline" data-testid="filter-clear">Clear filters</button>}
        </div>
        {error ? <div className="p-4"><ErrorNote text={error} /></div> : (
          <DataTable columns={cfg.columns} rows={data?.items} loading={loading} testid={`${entity}-table`} onRowClick={(r) => nav(`/app/${entity}/${r.id}`)}
            sort={sort} onSort={(s) => { setSort(s); setPage(0); }} empty={active || q ? "No records match these filters" : "No records yet"} />
        )}
        <div className="flex items-center justify-between px-4 py-3 text-xs text-slate-500">
          <span>Page {page + 1} of {pages}</span>
          <div className="flex gap-2">
            <Button size="sm" variant="outline" disabled={page === 0} onClick={() => setPage(page - 1)} data-testid="page-prev">Prev</Button>
            <Button size="sm" variant="outline" disabled={page + 1 >= pages} onClick={() => setPage(page + 1)} data-testid="page-next">Next</Button>
          </div>
        </div>
      </Panel>
      {cfg.customCreate === "journal" ? (
        <JournalForm open={open} onOpenChange={setOpen} onSaved={(j) => nav(`/app/journals/${j.id}`)} />
      ) : cfg.fields && (
        <FormDialog open={open} onOpenChange={setOpen} title={`New ${cfg.singular.toLowerCase()}`} testid={entity}
          fields={cfg.upload ? [...cfg.fields, { key: "file", type: "file", label: "File (max 10 MB)", required: !cfg.optionalFile }] : cfg.fields}
          onSubmit={async ({ file, ...form }) => { if (file) { const f = await uploadFile(api, file); form.file_id = f.file_id; form.filename = f.filename; } const r = await api.post(`/v1/${entity}`, form); toast.success(`${cfg.singular} created`); reload(); if (r.data.duplicate_of) toast.warning(`Possible duplicate of ${r.data.duplicate_of}`); }} />
      )}
    </>
  );
}
