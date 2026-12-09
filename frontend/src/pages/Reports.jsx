import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ArrowLeft, Download, FileText, Printer, Search } from "lucide-react";
import { Button } from "@/components/ui/button";
import DataTable from "@/components/common/DataTable";
import { ErrorNote, Loading, PageHeader, Panel } from "@/components/common/ui";
import { useApi, useFetch } from "@/lib/api";
import { download, fdatetime, inr, label, toCsv } from "@/lib/format";

const MONEY = /value|amount|debit|credit|total|net|tax|outstanding|cgst|sgst|igst|closing|budget|revenue|weighted|unit_cost|rate|balance/;

export function ReportCatalog() {
  const { data, error, loading } = useFetch("/reports");
  const [q, setQ] = useState("");
  if (error) return <ErrorNote text={error} />;
  if (loading && !data) return <Loading />;
  const groups = {};
  data.filter((r) => `${r.id} ${r.name}`.toLowerCase().includes(q.toLowerCase())).forEach((r) => (groups[r.module] = [...(groups[r.module] || []), r]));
  return (
    <>
      <PageHeader eyebrow="Analytics" title="Report catalogue" subtitle={`${data.length} reports available to your role. Exports respect your permissions.`}>
        <label className="relative block w-64"><Search className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
          <input data-testid="report-search-input" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find a report" className="w-full rounded-md border border-slate-200 py-2 pl-9 pr-3 text-sm outline-none focus:border-yellow-500" /></label>
      </PageHeader>
      <div className="grid gap-6 md:grid-cols-2 xl:grid-cols-3">
        {Object.entries(groups).map(([m, rs]) => (
          <Panel key={m} title={label(m === "crm" ? "CRM & Sales" : m)}>
            <ul className="divide-y divide-slate-100">
              {rs.map((r) => (
                <li key={r.id}>
                  <Link to={`/app/reports/${r.id}`} data-testid={`report-link-${r.id}`} className="flex items-center gap-3 px-5 py-3 text-sm transition-colors hover:bg-yellow-50/50">
                    <FileText className="h-4 w-4 text-slate-400" /><span className="font-num text-xs text-slate-400">{r.id}</span><span className="font-medium text-slate-800">{r.name}</span>
                  </Link>
                </li>
              ))}
            </ul>
          </Panel>
        ))}
      </div>
    </>
  );
}

export function ReportView() {
  const { rid } = useParams();
  const { api, me } = useApi();
  const [range, setRange] = useState({ from: "", to: "" });
  const [applied, setApplied] = useState({ from: "", to: "" });
  const qs = new URLSearchParams(Object.entries(applied).filter(([, v]) => v)).toString();
  const { data, error, loading } = useFetch(`/reports/${rid}${qs ? `?${qs}` : ""}`, [qs]);
  const [q, setQ] = useState("");
  if (error) return <><Link to="/app/reports" className="text-sm text-slate-500">← Reports</Link><ErrorNote text={error} /></>;
  if (loading && !data) return <Loading />;
  const cols = data.columns.map((c) => ({ key: c, label: label(c), type: MONEY.test(c) && typeof data.rows[0]?.[c] === "number" ? "inr" : typeof data.rows[0]?.[c] === "number" ? "num" : undefined }));
  const rows = data.rows.filter((r) => !q || JSON.stringify(r).toLowerCase().includes(q.toLowerCase()));
  const csv = () => {
    download(`${data.id}-${data.name.replace(/\s+/g, "-").toLowerCase()}.csv`, toCsv(data.columns, rows));
    api.post(`/reports/${rid}/export-log`, { format: "csv", rows: rows.length }).catch(() => {});
  };
  return (
    <>
      <Link to="/app/reports" className="no-print inline-flex items-center gap-1 text-sm text-slate-500 hover:text-slate-900" data-testid="back-to-reports"><ArrowLeft className="h-4 w-4" />Reports</Link>
      <PageHeader eyebrow={`${data.id} · ${label(data.module)}`} title={data.name}
        subtitle={`${me.organization?.name} · Generated ${fdatetime(data.generated_at)} · ${data.currency} · ${data.timezone} · ${data.row_count} rows`}>
        <div className="no-print flex gap-2">
          <Button variant="outline" onClick={csv} data-testid="report-export-csv"><Download className="mr-1.5 h-4 w-4" />CSV</Button>
          <Button variant="outline" onClick={() => { window.print(); api.post(`/reports/${rid}/export-log`, { format: "pdf", rows: rows.length }).catch(() => {}); }} data-testid="report-print"><Printer className="mr-1.5 h-4 w-4" />PDF</Button>
        </div>
      </PageHeader>
      <Panel className="no-print">
        <div className="flex flex-wrap items-end gap-3 p-4">
          <label className="space-y-1"><span className="text-xs text-slate-500">From</span><input data-testid="report-from" type="date" value={range.from} onChange={(e) => setRange({ ...range, from: e.target.value })} className="block rounded-md border border-slate-200 px-3 py-1.5 text-sm" /></label>
          <label className="space-y-1"><span className="text-xs text-slate-500">To / As of</span><input data-testid="report-to" type="date" value={range.to} onChange={(e) => setRange({ ...range, to: e.target.value })} className="block rounded-md border border-slate-200 px-3 py-1.5 text-sm" /></label>
          <Button size="sm" onClick={() => setApplied(range)} className="bg-yellow-400 text-slate-900 hover:bg-yellow-300" data-testid="report-apply">Apply</Button>
          <input data-testid="report-filter-input" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Filter rows…" className="ml-auto rounded-md border border-slate-200 px-3 py-1.5 text-sm" />
        </div>
      </Panel>
      <Panel className="print-area">
        <DataTable columns={cols} rows={rows} testid="report-table" empty="No rows for these filters" />
        {Object.keys(data.totals).length > 0 && (
          <div className="flex flex-wrap justify-end gap-6 border-t border-slate-200 bg-slate-50 px-5 py-3 text-sm" data-testid="report-totals">
            {Object.entries(data.totals).map(([k, v]) => <span key={k}><span className="text-slate-500">{label(k)}: </span><span className="font-num font-semibold">{MONEY.test(k) ? inr(v) : v}</span></span>)}
          </div>
        )}
      </Panel>
    </>
  );
}
