import { useEffect, useRef, useState } from "react";
import { useParams } from "react-router-dom";
import axios from "axios";
import { CheckCircle2, UserRound } from "lucide-react";
import { Toaster, toast } from "sonner";
import { Button } from "@/components/ui/button";
import SelfieCamera from "@/components/reception/SelfieCamera";
import { errMsg } from "@/lib/api";
import { logoUrl } from "@/lib/theme";

const API = `${process.env.REACT_APP_BACKEND_URL}/api/public`;
const BLANK = { visitor_name: "", phone: "", email: "", company: "", purpose: "", vehicle_no: "", host_id: "" };
const inp = "h-12 w-full rounded-lg border border-slate-300 bg-white px-4 text-base focus:border-yellow-500 focus:outline-none";

function HostPicker({ site, value, onPick }) {
  const [q, setQ] = useState("");
  const [rows, setRows] = useState([]);
  useEffect(() => {
    if (q.length < 2 || value?.name === q) { setRows([]); return undefined; }
    const t = setTimeout(() => axios.get(`${API}/reception/${site}/hosts`, { params: { q } }).then((r) => setRows(r.data)).catch(() => setRows([])), 250);
    return () => clearTimeout(t);
  }, [q, site, value]);
  return (
    <div className="relative">
      <input className={inp} placeholder="Who are you visiting? (type a name)" value={value ? value.name : q} onChange={(e) => { onPick(null); setQ(e.target.value); }} data-testid="reg-host-search" />
      {rows.length > 0 && !value && (
        <ul className="absolute z-10 mt-1 w-full overflow-hidden rounded-lg border border-slate-200 bg-white shadow-lg" data-testid="reg-host-results">
          {rows.map((h) => <li key={h.user_id}><button type="button" className="w-full px-4 py-3 text-left hover:bg-yellow-50" onClick={() => { onPick(h); setQ(h.name); setRows([]); }} data-testid="reg-host-option">{h.name}{h.department && <span className="text-xs text-slate-500"> · {h.department}</span>}</button></li>)}
        </ul>
      )}
    </div>
  );
}

export function RegisterFlow({ site, invite, kiosk = false, onReset }) {
  const [info, setInfo] = useState(null);
  const [step, setStep] = useState("details");
  const [form, setForm] = useState(BLANK);
  const [host, setHost] = useState(null);
  const [res, setRes] = useState(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);
  const idle = useRef(null);
  useEffect(() => {
    const url = invite ? `${API}/visitor-invite/${invite}` : `${API}/reception/${site}`;
    axios.get(url).then((r) => { setInfo(r.data); if (r.data.details) setForm((f) => ({ ...f, ...r.data.details })); }).catch((e) => setErr(errMsg(e)));
  }, [site, invite]);
  const reset = () => { setForm(BLANK); setHost(null); setRes(null); setStep("details"); onReset?.(); };
  useEffect(() => {
    if (!kiosk || !info) return undefined;
    const ms = (step === "done" ? 20 : info.kiosk_timeout_seconds || 90) * 1000;
    const arm = () => { clearTimeout(idle.current); idle.current = setTimeout(reset, ms); };
    arm();
    ["pointerdown", "keydown"].forEach((e) => window.addEventListener(e, arm));
    return () => { clearTimeout(idle.current); ["pointerdown", "keydown"].forEach((e) => window.removeEventListener(e, arm)); };
  }, [kiosk, info, step]); // eslint-disable-line react-hooks/exhaustive-deps
  const f = (k) => ({ value: form[k], onChange: (e) => setForm({ ...form, [k]: e.target.value }), "data-testid": `reg-${k}` });
  const submit = async (e) => {
    e.preventDefault();
    if (!invite && !host) { toast.error("Choose the person you are visiting"); return; }
    setBusy(true);
    try {
      const url = invite ? `${API}/visitor-invite/${invite}/register` : `${API}/reception/${site}/register`;
      const r = await axios.post(url, { ...form, host_id: host?.user_id, kiosk });
      setRes(r.data); setStep(r.data.require_photo === false ? "done" : "photo");
    } catch (e2) { toast.error(errMsg(e2)); } finally { setBusy(false); }
  };
  const upload = async (blob) => {
    setBusy(true);
    try { const fd = new FormData(); fd.append("file", blob, "selfie.jpg"); await axios.post(`${API}/reception/photo/${res.reg_token}`, fd); setStep("done"); } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  const skip = async (reason) => {
    setBusy(true);
    try { await axios.post(`${API}/reception/photo/${res.reg_token}/skip`, { reason }); setStep("done"); } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  if (err) return <p className="p-10 text-center text-red-700" data-testid="reg-error">{err}</p>;
  if (!info) return <p className="p-10 text-center text-sm text-slate-500">Loading…</p>;
  return (
    <div className="mx-auto w-full max-w-lg space-y-6 p-5" data-testid="register-flow">
      <Toaster richColors position="top-center" />
      <header className="flex items-center gap-3">
        {info.logo_file_id ? <img src={logoUrl(info.logo_file_id)} alt="" className="h-10 max-w-[140px] object-contain" /> : <UserRound className="h-8 w-8 text-yellow-500" />}
        <div><p className="text-xs font-semibold uppercase tracking-widest text-yellow-600">Visitor registration</p><h1 className="text-xl font-bold text-slate-900" data-testid="reg-site">{info.site_name}</h1></div>
      </header>
      <ol className="flex gap-2 text-xs font-semibold" aria-label="Steps">
        {["Your details", "Photo", "Done"].map((s, i) => <li key={s} className={`flex-1 rounded-full py-1.5 text-center ${["details", "photo", "done"].indexOf(step) >= i ? "bg-slate-900 text-yellow-400" : "bg-slate-100 text-slate-400"}`}>{s}</li>)}
      </ol>
      {step === "details" && (
        <form onSubmit={submit} className="space-y-3">
          {invite && info.host_name && <p className="rounded-lg bg-yellow-50 p-3 text-sm">You're visiting <strong>{info.host_name}</strong>.</p>}
          <input required className={inp} placeholder="Full name" {...f("visitor_name")} />
          <input required className={inp} type="tel" placeholder="Mobile number" {...f("phone")} />
          <input className={inp} type="email" placeholder="Email (optional)" {...f("email")} />
          <input className={inp} placeholder="Your company / organisation" {...f("company")} />
          {!invite && <HostPicker site={site} value={host} onPick={setHost} />}
          <input required className={inp} placeholder="Purpose of visit" {...f("purpose")} />
          <input className={inp} placeholder="Vehicle number (optional)" {...f("vehicle_no")} />
          <p className="text-xs text-slate-500">We use these details and your photo only for your visitor pass and site security. Photos are deleted automatically after the retention period.</p>
          <Button type="submit" disabled={busy} className="h-12 w-full bg-yellow-400 text-base text-slate-900 hover:bg-yellow-300" data-testid="reg-submit">Continue</Button>
        </form>
      )}
      {step === "photo" && (
        <div className="space-y-3"><p className="text-sm text-slate-600">Take a clear photo of your face for your visitor pass. You can preview and retake it.</p>
          <SelfieCamera onConfirm={upload} onSkip={skip} busy={busy} /></div>
      )}
      {step === "done" && (
        <div className="space-y-4 rounded-2xl bg-emerald-50 p-6 text-center" data-testid="reg-done">
          <CheckCircle2 className="mx-auto h-12 w-12 text-emerald-600" />
          <p className="text-lg font-semibold text-slate-900">Thank you, {form.visitor_name.split(" ")[0]}!</p>
          <p className="text-sm text-slate-700">Your reference is <strong className="font-num" data-testid="reg-reference">{res?.reference}</strong>.
            {res?.status === "pending_approval" ? " We've asked your host to approve the visit." : " Please see reception to collect your visitor pass."}</p>
          {kiosk && <Button className="h-12 w-full" variant="outline" onClick={reset} data-testid="reg-new">Next visitor</Button>}
        </div>
      )}
    </div>
  );
}

export default function PublicVisit() {
  const { siteToken, token } = useParams();
  return <div className="min-h-screen bg-slate-50"><RegisterFlow site={siteToken} invite={token} /></div>;
}
