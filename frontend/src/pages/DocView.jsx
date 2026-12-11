import { Link, useNavigate } from "react-router-dom";
import { Pencil, Printer } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import ActionBar from "@/components/common/ActionBar";
import DataTable from "@/components/common/DataTable";
import { PageHeader, Panel, StatusBadge } from "@/components/common/ui";
import EInvoicePanel, { IrnPrint } from "@/components/finance/EInvoicePanel";
import { BillTo, InvoiceFooter } from "@/components/finance/InvoiceSheet";
import { logoUrl } from "@/lib/theme";
import { ShipPanel } from "@/components/facilities/WorkOrderPanel";
import { RESOURCES } from "@/config/resources";
import { useApi, useFetch } from "@/lib/api";
import { fdate, inr } from "@/lib/format";
import { Totals } from "@/pages/DocEditor";
import { History } from "@/pages/RecordDetail";

const EDITABLE = { quotes: ["draft", "rejected"], invoices: ["draft"], bills: ["draft"], purchase_orders: ["draft", "rejected"], sales_orders: ["confirmed"] };
const wh = [{ key: "warehouse_id", type: "ref", entity: "warehouses", label: "Warehouse", required: true }];
const pay = [{ key: "amount", type: "number", required: true, label: "Amount (₹)" }, { key: "date", type: "date", label: "Payment date" },
  { key: "mode", type: "select", options: ["neft", "rtgs", "upi", "cheque", "cash", "card"] }, { key: "reference", label: "UTR / reference" }];

const ACTIONS = {
  quotes: [{ name: "submit", label: "Submit for approval", primary: true, when: (r) => ["draft", "rejected"].includes(r.status) },
    { name: "accept", label: "Customer accepted", primary: true, when: (r) => r.status === "approved" },
    { name: "revise", label: "Revise", when: (r) => ["approved", "rejected"].includes(r.status), confirm: "Create a new revision as draft?" }],
  sales_orders: [{ name: "fulfill", label: "Pick, pack & ship", primary: true, when: (r) => r.status === "confirmed" && !r.has_shipments },
    { name: "invoice", label: "Create invoice", when: (r) => !r.invoice_id && r.status !== "cancelled" },
    { name: "cancel", label: "Cancel order", danger: true, when: (r) => r.status === "confirmed" && !r.invoice_id, prompt: { key: "reason", label: "Cancellation reason" } }],
  purchase_orders: [{ name: "submit", label: "Submit for approval", primary: true, when: (r) => ["draft", "rejected"].includes(r.status) },
    { name: "receive", label: "Goods receipt", primary: true, when: (r) => ["approved", "partially_received"].includes(r.status) },
    { name: "bill", label: "Create vendor bill", when: (r) => ["received", "partially_received"].includes(r.status) && r.lines.some((l) => (l.accepted_qty ?? (l.received_qty || 0) - (l.rejected_qty || 0)) > (l.billed_qty || 0)) }],
  invoices: [{ name: "post", label: "Post to ledger", primary: true, when: (r) => r.status === "draft", confirm: "Posting is final: the invoice becomes immutable and a journal is created." }],
  bills: [{ name: "check_match", label: "Check 3-way match", when: (r) => r.status === "draft" && r.purchase_order_id },
    { name: "post", label: "Post to ledger", primary: true, when: (r) => r.status === "draft" && r.match?.status !== "exception", confirm: "Posting is final and creates an Accounts Payable journal. Bills from a PO are checked against the PO and goods receipt first." },
    { name: "post_override", label: "Post with override", danger: true, roles: ["admin", "finance"], when: (r) => r.status === "draft" && r.match?.status === "exception",
      prompt: { key: "override_reason", label: "Why is it OK to post despite the match exception?" } }],
};

function PaymentButton({ entity, rec, reload }) {
  const { api, me } = useApi();
  if (!me.permissions.payments?.write || !["posted", "partially_paid"].includes(rec.status)) return null;
  const key = entity === "invoices" ? "invoice_id" : "bill_id";
  const extra = { pay: pay.map((f) => (f.key === "amount" ? { ...f, default: rec.balance } : f)) };
  return (
    <ActionBar entity="payments" record={rec} extraFields={extra} actions={[{ name: "pay", label: entity === "invoices" ? "Record receipt" : "Record payment", primary: true }]}
      onDone={reload} runOverride={async (b) => { await api.post("/v1/payments", { ...b, [key]: rec.id }, { headers: { "Idempotency-Key": `${rec.id}-${Date.now()}` } }); toast.success("Payment recorded"); }} />
  );
}

export default function DocView({ entity, rec, reload }) {
  const cfg = RESOURCES[entity];
  const nav = useNavigate();
  const { me } = useApi();
  const pays = useFetch(["invoices", "bills"].includes(entity) ? `/v1/payments?${entity === "invoices" ? "invoice_id" : "bill_id"}=${rec.id}` : null, [rec.version]);
  const canEdit = me.permissions[entity]?.write && EDITABLE[entity].includes(rec.status);
  const acc = (l) => l.accepted_qty ?? (l.received_qty || 0) - (l.rejected_qty || 0);
  const receiveFields = rec.lines?.flatMap((l, i) => [{ key: String(i), type: "number", label: `${l.sku || l.description} — received now (pending ${l.qty - acc(l)})`, default: l.qty - acc(l) },
    { key: `rej_${i}`, type: "number", label: `${l.sku || l.description} — rejected at inspection`, default: 0 }]).concat([{ key: "inspection_note", label: "Inspection note" }]);
  const extra = { fulfill: rec.warehouse_id ? undefined : wh, accept: wh.map((f) => ({ ...f, required: false, label: "Ship-from warehouse (optional)" })),
    receive: [...(rec.warehouse_id ? [] : wh), ...(receiveFields || [])] };
  const party = rec.account_name || rec.vendor_name;
  const isInv = entity === "invoices";
  const org = me.organization || {};
  const links = [["quote_id", "quotes", rec.quote_number || "Quote"], ["sales_order_id", "sales_orders", "Sales order"], ["invoice_id", "invoices", "Invoice"],
    ["bill_id", "bills", "Vendor bill"], ["purchase_order_id", "purchase_orders", "Purchase order"], ["deal_id", "deals", "Deal"], ["project_id", "projects", "Project"]].filter(([k]) => rec[k]);
  return (
    <>
      <PageHeader eyebrow={cfg.singular} title={`${rec.number}${rec.revision > 1 ? ` · Rev ${rec.revision}` : ""}`}>
        <StatusBadge value={rec.status} testid="doc-status" />
        <div className="no-print flex flex-wrap gap-2">
          <ActionBar entity={entity} record={rec} actions={ACTIONS[entity]} onDone={reload}
            extraFields={Object.fromEntries(Object.entries(extra).filter(([, v]) => v))} transform={{ receive: (b) => {
              const { warehouse_id, inspection_note, ...q } = b;
              const pick = (rej) => Object.fromEntries(Object.entries(q).filter(([k]) => k.startsWith("rej_") === rej).map(([k, v]) => [k.replace("rej_", ""), v]));
              return { warehouse_id, inspection_note, quantities: pick(false), rejected: pick(true) };
            } }} />
          <PaymentButton entity={entity} rec={rec} reload={reload} />
          {canEdit && <Button size="sm" variant="outline" data-testid="doc-edit-button" onClick={() => nav(`/app/${entity}/${rec.id}/edit`)}><Pencil className="mr-1.5 h-4 w-4" />Edit</Button>}
          <Button size="sm" variant="outline" data-testid="doc-print-button" onClick={() => window.print()}><Printer className="mr-1.5 h-4 w-4" />Print / PDF</Button>
        </div>
      </PageHeader>
      {entity === "bills" && rec.match && rec.match.status !== "no_po" && (
        <div className={`no-print rounded-lg border p-4 text-sm ${rec.match.status === "matched" ? "border-emerald-200 bg-emerald-50 text-emerald-900" : "border-red-200 bg-red-50 text-red-900"}`} data-testid="bill-match-result">
          <p className="font-semibold">3-way match ({rec.match.po_number} · goods receipt · bill): {rec.match.status === "matched" ? "Matched" : "Exception"}{rec.match.override_reason && ` — overridden by ${rec.match.overridden_by}: “${rec.match.override_reason}”`}</p>
          {rec.match.issues?.map((i) => <p key={i}>• {i}</p>)}
        </div>
      )}
      {entity === "invoices" && rec.credited > 0 && <p className="no-print text-sm text-slate-600" data-testid="invoice-credited">Credit notes applied: ₹{rec.credited.toLocaleString("en-IN")}</p>}
      <Panel className="print-area" testid="doc-sheet">
        {isInv && (
          <div className="flex items-center justify-between gap-4 border-b border-slate-100 px-5 py-4 sm:px-6">
            {org.invoice_show_logo !== false && org.logo_file_id ? <img src={logoUrl(org.logo_file_id)} alt="" className="h-12 max-w-[200px] object-contain" data-testid="doc-logo" /> : <span />}
            <p className="text-lg font-bold tracking-widest text-slate-900" data-testid="doc-title">TAX INVOICE</p>
          </div>
        )}
        <div className={`grid gap-6 border-b border-slate-100 p-5 sm:p-6 ${isInv && org.invoice_show_ship_to !== false ? "sm:grid-cols-4" : "sm:grid-cols-3"}`}>
          <div>
            <p className="text-xs font-semibold uppercase tracking-wider text-slate-400">From</p>
            <p className="mt-1 font-semibold text-slate-900">{isInv ? org.legal_name || org.name : org.name}</p>
            <p className="text-xs text-slate-500">{me.organization?.address}</p>
            <p className="font-num text-xs text-slate-500">GSTIN {me.organization?.gstin}</p>
          </div>
          {isInv ? <BillTo rec={rec} org={org} /> : (
          <div>
            <p className="text-xs font-semibold uppercase tracking-wider text-slate-400">{rec.vendor_name ? "Vendor" : "Bill to"}</p>
            <p className="mt-1 font-semibold text-slate-900" data-testid="doc-party">{party}</p>
            <p className="text-xs text-slate-500">Place of supply: {rec.place_of_supply} ({rec.supply_type === "intra" ? "CGST+SGST" : "IGST"})</p>
          </div>)}
          <div className="space-y-1 text-sm sm:text-right">
            <p><span className="text-slate-400">Date </span>{fdate(rec.date)}</p>
            {rec.due_date && <p><span className="text-slate-400">Due </span>{fdate(rec.due_date)}</p>}
            {rec.customer_po_number && <p data-testid="doc-po-number" className="break-all"><span className="text-slate-400">Customer PO </span>{rec.customer_po_number}</p>}
            {rec.customer_po_number && rec.customer_po_date && <p className="whitespace-nowrap"><span className="text-slate-400">PO date </span>{fdate(rec.customer_po_date)}</p>}
            {rec.valid_until && <p><span className="text-slate-400">Valid until </span>{fdate(rec.valid_until)}</p>}
            {rec.balance !== undefined && ["invoices", "bills"].includes(entity) && <p className="no-print font-num font-semibold" data-testid="doc-balance">Outstanding {inr(rec.balance)}</p>}
          </div>
        </div>
        <DataTable testid="doc-lines-table" rows={isInv && org.invoice_show_discount === false ? rec.lines.map((l) => ({ ...l, rate: l.qty ? l.taxable / l.qty : l.rate })) : rec.lines} columns={[{ key: "description", label: "Item" }, { key: "hsn", label: "HSN/SAC", mono: true },
          { key: "qty", type: "num" }, ...(entity === "purchase_orders" ? [{ key: "received_qty", label: "Received", type: "num" }, { key: "accepted_qty", label: "Accepted", type: "num" }, { key: "rejected_qty", label: "Rejected", type: "num" }] : []), { key: "rate", type: "inr" },
          ...(isInv && org.invoice_show_discount === false ? [] : [{ key: "discount_pct", label: "Disc %", type: "num" }]), { key: "taxable", type: "inr" }, { key: "gst_rate", label: "GST %", type: "num" }, { key: "tax", label: "GST", type: "inr" }, { key: "amount", type: "inr" }]} />
        <Totals t={rec} intra={rec.supply_type === "intra"} />
        {rec.notes && <p className="border-t border-slate-100 p-5 text-sm text-slate-600">{rec.notes}</p>}
        {rec.receipts?.length > 0 && (
          <div className="border-t border-slate-100 p-5 text-sm" data-testid="po-receipts">
            <p className="mb-2 font-medium text-slate-800">Goods receipts</p>
            {rec.receipts.map((g, i) => (
              <p key={i} className="text-slate-600" data-testid={`po-receipt-${i}`}>
                {new Date(g.at).toLocaleString("en-IN", { timeZone: "Asia/Kolkata" })} · {g.by} · {g.lines.map((l) => `line ${l.line + 1}: ${l.received} received, ${l.accepted} accepted, ${l.rejected} rejected`).join("; ")}
                {g.inspection_note && ` — ${g.inspection_note}`}
              </p>
            ))}
          </div>
        )}
        {entity === "invoices" && <IrnPrint rec={rec} />}
        {isInv && <InvoiceFooter rec={rec} org={org} />}
      </Panel>
      {entity === "invoices" && <EInvoicePanel rec={rec} reload={reload} />}
      {entity === "sales_orders" && <ShipPanel rec={rec} reload={reload} />}
      {links.length > 0 && (
        <div className="no-print flex flex-wrap gap-2">{links.map(([k, e, l]) => <Link key={k} to={`/app/${e}/${rec[k]}`} data-testid={`doc-link-${e}`} className="rounded-full border border-slate-200 bg-white px-3 py-1 text-xs text-slate-700 hover:border-yellow-500">{l} →</Link>)}</div>
      )}
      {pays.data?.items?.length > 0 && (
        <Panel title="Payments" className="no-print">
          <DataTable testid="doc-payments-table" rows={pays.data.items} columns={RESOURCES.payments.columns} />
        </Panel>
      )}
      <div className="no-print"><History items={rec._history} /></div>
    </>
  );
}
