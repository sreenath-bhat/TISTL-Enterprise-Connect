import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import axios from "axios";
import { CheckCircle2, Circle, FileUp, ShieldCheck } from "lucide-react";
import { Toaster, toast } from "sonner";
import { Button } from "@/components/ui/button";
import { inputCls } from "@/components/common/FormDialog";
import { errMsg } from "@/lib/api";
import { label } from "@/lib/format";

const API = `${process.env.REACT_APP_BACKEND_URL}/api/public/vendor-onboarding`;
const STATES = ["Andhra Pradesh", "Assam", "Bihar", "Chhattisgarh", "Delhi", "Goa", "Gujarat", "Haryana", "Himachal Pradesh", "Jammu and Kashmir", "Jharkhand", "Karnataka", "Kerala",
  "Madhya Pradesh", "Maharashtra", "Odisha", "Puducherry", "Punjab", "Rajasthan", "Tamil Nadu", "Telangana", "Uttar Pradesh", "Uttarakhand", "West Bengal", "Other"];
const GROUPS = [
  ["Company", [["legal_name", "Legal / registered name"], ["vendor_type", "Supplies", ["goods", "services", "goods_and_services"]], ["category", "What you supply"], ["website", "Website"]]],
  ["Contact", [["contact_person", "Contact person"], ["email", "Email"], ["phone", "Phone"]]],
  ["Registered address", [["address_line1", "Address line 1"], ["address_line2", "Address line 2"], ["city", "City"], ["state", "State", STATES], ["pincode", "PIN code"]]],
  ["Tax", [["gst_registration", "GST registration", ["registered", "composition", "unregistered"]], ["gstin", "GSTIN"], ["pan", "PAN"], ["msme_number", "MSME / Udyam no."], ["msme_type", "MSME category", ["", "micro", "small", "medium"]]]],
  ["Bank account for payments", [["bank_account_name", "Account holder name"], ["bank_account_number", "Account number"], ["bank_ifsc", "IFSC"], ["bank_name", "Bank & branch"]]],
];

export default function VendorPortal() {
  const { token } = useParams();
  const [d, setD] = useState(null);
  const [form, setForm] = useState({});
  const [err, setErr] = useState(null);
  const [busy, setBusy] = useState(false);
  const [docType, setDocType] = useState("gst_certificate");
  const load = (r) => { setD(r.data); setForm(r.data.details); };
  useEffect(() => { axios.get(`${API}/${token}`).then(load).catch((e) => setErr(errMsg(e))); }, [token]);
  const run = async (fn, ok) => { setBusy(true); try { load(await fn()); toast.success(ok); } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); } };
  const upload = (file) => {
    if (!file) return;
    const fd = new FormData(); fd.append("doc_type", docType); fd.append("file", file);
    run(() => axios.post(`${API}/${token}/documents`, fd), `${label(docType)} uploaded`);
  };
  if (err) return <div className="grid min-h-screen place-items-center bg-slate-50 p-6"><p className="max-w-sm text-center text-red-700" data-testid="portal-error">{err}</p></div>;
  if (!d) return <div className="grid min-h-screen place-items-center text-sm text-slate-500">Loading…</div>;
  const ro = !d.editable;
  return (
    <div className="min-h-screen bg-slate-50">
      <Toaster richColors position="top-center" />
      <header className="bg-[#0B1220] px-5 py-5 text-white sm:px-10">
        <p className="text-xs font-semibold uppercase tracking-widest text-yellow-400">Vendor registration</p>
        <h1 className="mt-1 text-2xl font-bold sm:text-3xl" data-testid="portal-title">{d.company}</h1>
        <p className="mt-1 text-sm text-slate-300">for <strong>{d.vendor_name}</strong> · your details are shared only with {d.company}</p>
      </header>
      <main className="mx-auto grid max-w-5xl gap-6 p-4 sm:p-8 lg:grid-cols-[1fr_300px]">
        <div className="space-y-5">
          {ro && <p className="rounded-lg border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-900" data-testid="portal-submitted"><ShieldCheck className="mr-1.5 inline h-4 w-4" />Thank you — your registration was submitted and is {label(d.status).toLowerCase()}. {d.company} will contact you.</p>}
          {GROUPS.map(([title, fields]) => (
            <section key={title} className="rounded-xl border border-slate-200 bg-white p-5">
              <h2 className="mb-3 text-base font-semibold text-slate-900">{title}</h2>
              <div className="grid gap-3 sm:grid-cols-2">
                {fields.map(([k, l, opts]) => (
                  <label key={k} className="space-y-1"><span className="text-xs font-medium text-slate-600">{l}</span>
                    {opts ? <select disabled={ro} className={inputCls} value={form[k] || ""} onChange={(e) => setForm({ ...form, [k]: e.target.value })} data-testid={`portal-${k}`}>{opts.map((o) => <option key={o} value={o}>{o ? label(o) : "—"}</option>)}</select>
                      : <input disabled={ro} className={inputCls} value={form[k] || ""} onChange={(e) => setForm({ ...form, [k]: e.target.value })} data-testid={`portal-${k}`} />}
                  </label>
                ))}
              </div>
            </section>
          ))}
          {!ro && <Button disabled={busy} className="h-11 bg-yellow-400 px-6 text-slate-900 hover:bg-yellow-300" onClick={() => run(() => axios.put(`${API}/${token}`, form), "Details saved")} data-testid="portal-save">Save details</Button>}
        </div>
        <aside className="space-y-5">
          <section className="rounded-xl border border-slate-200 bg-white p-5" data-testid="portal-checklist">
            <h2 className="mb-2 text-base font-semibold text-slate-900">Checklist</h2>
            {d.checklist.items.map((i) => <p key={i.key} className="flex items-start gap-2 py-1 text-sm" data-testid={`portal-check-${i.key}`}>{i.done ? <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" /> : <Circle className="mt-0.5 h-4 w-4 shrink-0 text-slate-300" />}{i.label}</p>)}
          </section>
          <section className="rounded-xl border border-slate-200 bg-white p-5">
            <h2 className="mb-2 text-base font-semibold text-slate-900">Documents</h2>
            {d.documents.map((x) => <p key={x.id} className="truncate text-sm text-slate-600" data-testid="portal-doc">• {label(x.doc_type)} — {x.filename}</p>)}
            {!ro && (
              <div className="mt-3 space-y-2">
                <select className={inputCls} value={docType} onChange={(e) => setDocType(e.target.value)} data-testid="portal-doc-type">{d.doc_types.map((t) => <option key={t} value={t}>{label(t)}</option>)}</select>
                <label className="flex cursor-pointer items-center justify-center gap-2 rounded-md border-2 border-dashed border-slate-300 p-3 text-sm font-medium hover:border-yellow-400" data-testid="portal-upload">
                  <FileUp className="h-4 w-4" />Upload PDF / JPG / PNG<input type="file" accept=".pdf,.jpg,.jpeg,.png" className="hidden" data-testid="portal-file-input" onChange={(e) => { upload(e.target.files?.[0]); e.target.value = ""; }} />
                </label>
              </div>
            )}
          </section>
          {!ro && <Button disabled={busy || !d.checklist.ready} className="h-11 w-full bg-slate-900 text-yellow-400 hover:bg-slate-800" onClick={() => run(() => axios.post(`${API}/${token}/submit`), "Submitted for approval")} data-testid="portal-submit">Submit registration</Button>}
        </aside>
      </main>
    </div>
  );
}
