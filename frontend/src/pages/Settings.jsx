import { useEffect, useState } from "react";
import { EInvoiceSettings } from "@/components/finance/EInvoicePanel";
import { uploadFile } from "@/lib/files";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/common/FormDialog";
import { PageHeader, Panel } from "@/components/common/ui";
import { STATES } from "@/config/resources";
import { errMsg, useApi } from "@/lib/api";

const PRINT_FLAGS = ["invoice_show_logo", "invoice_show_ship_to", "invoice_show_discount", "invoice_show_bank", "invoice_show_signatory"];
const SECTIONS = [
  { title: "Legal entity", fields: [{ key: "name", label: "Display name", required: true }, { key: "legal_name" }, { key: "gstin", label: "GSTIN" }, { key: "pan", label: "PAN" }, { key: "tan", label: "TAN (for Form 16)" },
    { key: "state", type: "select", options: STATES, label: "State (for GST place of supply)" }, { key: "city" }, { key: "address", type: "textarea" }] },
  { title: "Localisation & books", fields: [{ key: "currency", type: "select", options: ["INR", "USD", "AED", "SGD"] }, { key: "timezone", type: "select", options: ["Asia/Kolkata", "Asia/Dubai", "Asia/Singapore", "UTC"] },
    { key: "fiscal_start", label: "Fiscal year start (MM-DD)" }, { key: "books_locked_until", type: "date", label: "Books locked up to (period close)" }] },
  { title: "Invoice print & bank details", fields: [{ key: "bank_account_name", label: "Beneficiary name" }, { key: "bank_name", label: "Bank name" },
    { key: "bank_account_number", label: "Account number" }, { key: "bank_ifsc", label: "IFSC" }, { key: "bank_branch", label: "Branch" }, { key: "upi_id", label: "UPI ID (optional)" },
    { key: "signatory_name", label: "Authorised signatory name" }, { key: "signatory_designation", label: "Signatory designation" },
    { key: "signature_file_id", type: "file", accept: "image/png,image/jpeg", label: "Signature / stamp image (PNG/JPG, optional — upload a new one to replace)" }, { key: "invoice_terms", type: "textarea", label: "Terms printed on invoices" },
    { key: "invoice_show_logo", type: "checkbox", label: "Print company logo" }, { key: "invoice_show_ship_to", type: "checkbox", label: "Show ship-to address" },
    { key: "invoice_show_discount", type: "checkbox", label: "Show discount column" }, { key: "invoice_show_bank", type: "checkbox", label: "Print bank details" },
    { key: "invoice_show_signatory", type: "checkbox", label: "Print 'For company' & authorised signatory" }] },
  { title: "Approval thresholds", fields: [{ key: "discount_approval_threshold", type: "number", label: "Quote discount needing approval (%)" },
    { key: "po_approval_threshold", type: "number", label: "Purchase order value needing approval (₹)" }] },
];

export default function Settings() {
  const { api, me, refreshMe } = useApi();
  const withDefaults = (o) => ({ ...o, ...Object.fromEntries(PRINT_FLAGS.map((k) => [k, o?.[k] !== false])) });
  const [form, setForm] = useState(withDefaults(me.organization || {}));
  const [busy, setBusy] = useState(false);
  useEffect(() => setForm(withDefaults(me.organization || {})), [me.organization]);
  const save = async (e) => {
    e.preventDefault();
    setBusy(true);
    try {
      const body = { ...form };
      if (body.signature_file_id instanceof File) body.signature_file_id = (await uploadFile(api, body.signature_file_id)).file_id;
      await api.patch("/organization", body); toast.success("Organization settings saved"); refreshMe(); } catch (err) { toast.error(errMsg(err)); } finally { setBusy(false); }
  };
  return (
    <form onSubmit={save} className="space-y-6">
      <PageHeader eyebrow="Administration" title="Organization settings" subtitle={`Plan: ${me.organization?.plan} · ${me.organization?.seat_limit} seats · Tenant isolated`}>
        <Button type="submit" disabled={busy} className="bg-yellow-400 text-slate-900 hover:bg-yellow-300" data-testid="settings-save-button">{busy ? "Saving…" : "Save changes"}</Button>
      </PageHeader>
      {SECTIONS.map((s) => (
        <Panel key={s.title} title={s.title}>
          <div className="grid gap-4 p-4 sm:grid-cols-2 sm:p-5">
            {s.fields.map((f) => <Field key={f.key} f={f} prefix="settings" value={form[f.key]} onChange={(v) => setForm((x) => ({ ...x, [f.key]: v }))} />)}
          </div>
        </Panel>
      ))}
      <EInvoiceSettings />
    </form>
  );
}
