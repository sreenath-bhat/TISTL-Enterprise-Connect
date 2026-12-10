import { useSearchParams } from "react-router-dom";
import { AlertTriangle, Download } from "lucide-react";
import { Button } from "@/components/ui/button";
import DataTable from "@/components/common/DataTable";
import { ErrorNote, Loading, PageHeader, Panel, Stat } from "@/components/common/ui";
import { useFetch } from "@/lib/api";
import { inr } from "@/lib/format";

const lastMonth = () => { const d = new Date(); d.setDate(1); d.setMonth(d.getMonth() - 1); return d.toLocaleDateString("en-CA").slice(0, 7); };
const COLS = [{ key: "label", label: "Section" }, { key: "count", label: "Records", type: "num" }, { key: "txval", label: "Taxable value", type: "inr" },
  { key: "iamt", label: "IGST", type: "inr" }, { key: "camt", label: "CGST", type: "inr" }, { key: "samt", label: "SGST", type: "inr" }];

function download(data) {
  const blob = new Blob([JSON.stringify(data.json, null, 2)], { type: "application/json" });
  const a = Object.assign(document.createElement("a"), { href: URL.createObjectURL(blob), download: `${data.form.toUpperCase()}_${data.gstin}_${data.json.fp || data.json.ret_period}.json` });
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 30000);
}

function Gstr3b({ d }) {
  const rows = [{ label: "3.1(a) Outward taxable supplies (net of credit notes)", ...d.outward }, { label: "3.1(c) Nil-rated / exempt", txval: d.nil_rated },
    { label: "4(A)(5) Eligible ITC — all other", ...d.itc }, { label: "4(D) Ineligible ITC (vendor without GSTIN)", ...d.itc_ineligible },
    { label: "6.1 Tax payable in cash (after set-off)", ...d.cash_payable }, { label: "ITC carried forward", ...d.itc_carry_forward }];
  return (
    <>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Output tax" value={inr(d.outward.iamt + d.outward.camt + d.outward.samt)} testid="gst3b-output" />
        <Stat label="Input credit" value={inr(d.itc.iamt + d.itc.camt + d.itc.samt)} testid="gst3b-itc" />
        <Stat label="Cash to pay" value={inr(d.cash_total)} testid="gst3b-cash" accent />
        <Stat label="Documents" value={`${d.invoices} inv · ${d.bills} bills`} hint={`${d.credit_notes} credit notes`} testid="gst3b-docs" />
      </div>
      <Panel title="GSTR-3B summary" testid="gst3b-table-panel"><DataTable testid="gst3b-table" rows={rows} columns={COLS.filter((c) => c.key !== "count")} /></Panel>
    </>
  );
}

export default function GstReturns() {
  const [q, setQ] = useSearchParams();
  const form = q.get("form") || "gstr1";
  const period = q.get("period") || lastMonth();
  const { data, error } = useFetch(`/compliance/gst-returns/${form}?period=${period}`, [form, period]);
  const set = (k, v) => setQ({ form, period, [k]: v });
  return (
    <>
      <PageHeader eyebrow="Compliance" title="GST return drafts" subtitle="Built from posted invoices, credit notes and vendor bills for the month. Review the figures, then download the JSON and upload it in the GST portal's offline tool — always verify before filing.">
        <input type="month" value={period} onChange={(e) => e.target.value && set("period", e.target.value)} className="h-9 rounded-md border border-slate-200 bg-white px-2 text-sm" data-testid="gst-period-input" />
        {data && <Button className="bg-yellow-400 text-slate-900 hover:bg-yellow-300" onClick={() => download(data)} data-testid="gst-download-json"><Download className="mr-1.5 h-4 w-4" />Download JSON</Button>}
      </PageHeader>
      <div className="flex gap-1.5">
        {[["gstr1", "GSTR-1 · outward supplies"], ["gstr3b", "GSTR-3B · summary & payment"]].map(([k, l]) => (
          <button key={k} onClick={() => set("form", k)} data-testid={`gst-tab-${k}`}
            className={`rounded-full px-3.5 py-1.5 text-xs font-semibold ${form === k ? "bg-slate-900 text-white" : "border border-slate-200 bg-white text-slate-600"}`}>{l}</button>
        ))}
      </div>
      {error && <ErrorNote text={error} />}
      {!data && !error && <Loading text="Preparing the return" />}
      {data && data.form === form && (
        <>
          {!data.gstin && <ErrorNote text="Your company GSTIN is missing — add it in Settings before uploading." />}
          {data.warnings.length > 0 && (
            <div className="rounded-lg border border-yellow-300 bg-yellow-50 p-4 text-sm text-yellow-900" data-testid="gst-warnings">
              <p className="mb-1 flex items-center gap-1.5 font-semibold"><AlertTriangle className="h-4 w-4" />Check before filing</p>
              {data.warnings.slice(0, 12).map((w) => <p key={w}>• {w}</p>)}
            </div>
          )}
          {form === "gstr1" ? (
            <>
              <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
                <Stat label="Invoices" value={data.invoices} testid="gst1-invoices" accent />
                <Stat label="B2B invoices" value={data.sections.b2b.count} testid="gst1-b2b" />
                <Stat label="Taxable value" value={inr(data.sections.hsn.txval)} testid="gst1-taxable" />
                <Stat label="Tax" value={inr(data.sections.hsn.iamt + data.sections.hsn.camt + data.sections.hsn.samt)} testid="gst1-tax" />
              </div>
              <Panel title={`GSTR-1 · ${period} · ${data.gstin}`} testid="gst1-table-panel"><DataTable testid="gst1-table" rows={Object.values(data.sections)} columns={COLS} /></Panel>
            </>
          ) : <Gstr3b d={data} />}
        </>
      )}
    </>
  );
}
