import { useState } from "react";
import { toast } from "sonner";
import { CheckCircle2, Circle, Copy, Mail, Upload } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Panel } from "@/components/common/ui";
import { inputCls } from "@/components/common/FormDialog";
import { errMsg, useApi, useFetch } from "@/lib/api";
import { uploadFile } from "@/lib/files";
import { label } from "@/lib/format";

const TYPES = ["gst_certificate", "pan_card", "cancelled_cheque", "bank_letter", "msme_certificate", "incorporation_certificate", "agreement", "nda", "other"];

function QuickUpload({ rec, done }) {
  const { api, me } = useApi();
  const [type, setType] = useState("gst_certificate");
  if (!me.permissions.vendor_documents?.write || !["onboarding", "rejected", "active"].includes(rec.status)) return null;
  const pick = async (file) => {
    if (!file) return;
    try {
      const f = await uploadFile(api, file);
      await api.post("/v1/vendor_documents", { vendor_id: rec.id, doc_type: type, file_id: f.file_id, filename: f.filename, title: label(type) });
      toast.success(`${label(type)} uploaded`);
      done();
    } catch (e) { toast.error(errMsg(e)); }
  };
  return (
    <div className="flex items-center gap-2">
      <select className={`${inputCls} h-8 w-48 py-0 text-xs`} value={type} onChange={(e) => setType(e.target.value)} data-testid="vendor-doc-type">{TYPES.map((t) => <option key={t} value={t}>{label(t)}</option>)}</select>
      <label className="inline-flex cursor-pointer items-center gap-1 rounded-md bg-yellow-400 px-3 py-1.5 text-xs font-semibold text-slate-900 hover:bg-yellow-300" data-testid="vendor-doc-upload">
        <Upload className="h-3.5 w-3.5" />Upload<input type="file" className="hidden" data-testid="vendor-doc-input" onChange={(e) => { pick(e.target.files?.[0]); e.target.value = ""; }} />
      </label>
    </div>
  );
}

function SendLink({ rec }) {
  const { api, me } = useApi();
  const [url, setUrl] = useState(null);
  if (!me.permissions.vendors?.write || !["onboarding", "rejected"].includes(rec.status)) return null;
  const make = async (send) => {
    try {
      if (!url) {
        const st = await api.get(`/vendors/${rec.id}/onboarding-link`);
        if (st.data.active && !window.confirm("A registration link was already shared with this vendor. Creating a new one stops the old link working. Continue?")) return;
      }
      const r = await api.post(`/vendors/${rec.id}/onboarding-link`, { send_email: send, token: url ? url.split("/").pop() : undefined });
      setUrl(r.data.url);
      if (send) r.data.emailed ? toast.success(`Registration link emailed to ${r.data.email}`) : toast.warning("Link created, but the email could not be sent — copy and share it instead");
      else { await navigator.clipboard?.writeText(r.data.url).catch(() => {}); toast.success("Link copied — share it with the vendor"); }
    } catch (e) { toast.error(errMsg(e)); }
  };
  return (
    <div className="border-b border-slate-100 bg-yellow-50/60 px-4 py-3 text-sm" data-testid="vendor-send-link">
      <p className="mb-2 text-slate-700">Let the vendor fill in their own details and upload documents through a private link (valid 14 days).</p>
      <div className="flex flex-wrap gap-2">
        <Button size="sm" className="bg-yellow-400 text-slate-900 hover:bg-yellow-300" disabled={!rec.email} onClick={() => make(true)} data-testid="vendor-email-link"><Mail className="mr-1 h-3.5 w-3.5" />{rec.email ? `Email link to ${rec.email}` : "Add an email to send"}</Button>
        <Button size="sm" variant="outline" onClick={() => make(false)} data-testid="vendor-copy-link"><Copy className="mr-1 h-3.5 w-3.5" />Copy link</Button>
      </div>
      {url && <p className="mt-2 break-all font-num text-xs text-slate-500" data-testid="vendor-link-url">{url}</p>}
    </div>
  );
}

export default function VendorPanel({ rec, reload }) {
  const { data, reload: again } = useFetch(`/vendors/${rec.id}/onboarding`, [rec.id, rec.version]);
  if (!data) return null;
  return (
    <Panel title={`Onboarding checklist${data.ready ? " — ready" : ""}`} testid="vendor-onboarding-checklist" action={<QuickUpload rec={rec} done={() => { again(); reload(); }} />}>
      <SendLink rec={rec} />
      {rec.bank_change_pending && <p className="border-b border-red-100 bg-red-50 px-4 py-2 text-sm text-red-800" data-testid="vendor-bank-change">Bank details were changed — the vendor must be re-approved before new POs or bills.</p>}
      <ul className="divide-y divide-slate-100">
        {data.items.map((i) => (
          <li key={i.key} className="flex items-center gap-2.5 px-4 py-2.5 text-sm" data-testid={`vendor-check-${i.key}`}>
            {i.done ? <CheckCircle2 className="h-4 w-4 text-emerald-600" /> : <Circle className={`h-4 w-4 ${i.optional ? "text-slate-300" : "text-yellow-600"}`} />}
            <span className={i.done ? "text-slate-500" : "text-slate-900"}>{i.label}</span>
          </li>
        ))}
      </ul>
      <p className="border-t border-slate-100 px-4 py-2.5 text-xs text-slate-500">Upload documents under Vendor Documents and agreements under Contracts (party: vendor). Submit for approval when every required item is ticked; only approved vendors can receive POs and bills.</p>
    </Panel>
  );
}
