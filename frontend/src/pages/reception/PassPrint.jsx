import { useEffect, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import axios from "axios";
import { QRCodeSVG } from "qrcode.react";
import { toast } from "sonner";
import { CheckCircle2, Printer, XCircle } from "lucide-react";
import { Button } from "@/components/ui/button";
import { RegisterFlow } from "@/pages/reception/PublicVisit";
import { errMsg, useApi } from "@/lib/api";
import { logoUrl } from "@/lib/theme";

const when = (v) => (v ? new Date(v.length === 16 ? `${v}:00+05:30` : v).toLocaleString("en-IN", { timeZone: "Asia/Kolkata", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "");
const SIZES = { badge: { width: "54mm", minHeight: "86mm" }, thermal: { width: "102mm", minHeight: "76mm" }, a4: { width: "180mm", minHeight: "120mm" } };

export function usePhoto(api, id, has) {
  const [url, setUrl] = useState(null);
  useEffect(() => {
    if (!has || !id) { setUrl(null); return undefined; }
    let u;
    api.get(`/reception/visitors/${id}/photo`, { responseType: "blob" }).then((r) => { u = URL.createObjectURL(r.data); setUrl(u); }).catch(() => setUrl(null));
    return () => u && URL.revokeObjectURL(u);
  }, [api, id, has]);
  return url;
}

export function PassCard({ p, photo, template }) {
  const t = template || p.template;
  const wide = t !== "badge";
  return (
    <div className="pass-card overflow-hidden border border-slate-300 bg-white text-slate-900" style={{ ...SIZES[t], fontFamily: "'IBM Plex Sans', sans-serif" }} data-testid="visitor-pass">
      <div className="flex items-center justify-between gap-2 bg-[#0B1220] px-3 py-2 text-white">
        {p.logo_file_id ? <img src={logoUrl(p.logo_file_id)} alt="" className="h-6 max-w-[80px] object-contain" /> : <span />}
        <span className="text-right text-[9px] font-semibold uppercase leading-tight tracking-wider text-yellow-400">{p.site_name}<br />Visitor</span>
      </div>
      <div className={`p-3 ${wide ? "grid grid-cols-[1fr_auto] gap-3" : "space-y-2 text-center"}`}>
        <div className={wide ? "flex gap-3" : "space-y-2"}>
          <div className={`${wide ? "h-24 w-20" : "mx-auto h-28 w-24"} shrink-0 overflow-hidden rounded bg-slate-100`}>{photo ? <img src={photo} alt="" className="h-full w-full object-cover" /> : <p className="grid h-full place-items-center p-1 text-[8px] text-slate-400">No photo — ID checked</p>}</div>
          <div className="min-w-0 space-y-0.5 text-[10px]">
            <p className="text-sm font-bold leading-tight" data-testid="pass-name">{p.visitor_name}</p>
            {p.company && <p className="font-medium text-slate-600">{p.company}</p>}
            <p className="font-num text-[11px] font-bold" data-testid="pass-number">{p.pass_number}</p>
            <p><span className="text-slate-500">Host </span>{p.host_name}{p.host_department ? ` · ${p.host_department}` : ""}</p>
            <p><span className="text-slate-500">Purpose </span>{p.purpose}</p>
            <p><span className="text-slate-500">In </span>{when(p.checked_in_at)}</p>
            <p className="font-semibold"><span className="font-normal text-slate-500">Valid until </span>{when(p.valid_until)}</p>
            {p.permitted_areas && <p><span className="text-slate-500">Areas </span>{p.permitted_areas}</p>}
          </div>
        </div>
        <div className={wide ? "" : "flex justify-center"}><QRCodeSVG value={`${window.location.origin}/verify/visit/${p.qr_token}`} size={wide ? 84 : 72} /></div>
      </div>
      <p className="border-t border-slate-200 px-3 py-1.5 text-[8px] leading-snug text-slate-500">{p.instructions}{p.reception_contact ? ` Reception: ${p.reception_contact}` : ""} · Ref {p.reference}</p>
    </div>
  );
}

export function VisitorPassPrint() {
  const { id } = useParams();
  const [sp] = useSearchParams();
  const { api } = useApi();
  const [p, setP] = useState(null);
  const [tpl, setTpl] = useState(sp.get("template") || "");
  const [reason, setReason] = useState("");
  const photo = usePhoto(api, id, p?.has_photo);
  useEffect(() => { api.get(`/reception/visitors/${id}/pass`).then((r) => { setP(r.data); setTpl((t) => t || r.data.template); }).catch((e) => toast.error(errMsg(e))); }, [api, id]);
  if (!p) return <p className="p-10 text-sm text-slate-500">Loading pass…</p>;
  const reprint = p.print_count > 0;
  const doPrint = async () => {
    try { const r = await api.post(`/reception/visitors/${id}/print`, { template: tpl, reason }); setP(r.data); setReason(""); setTimeout(() => window.print(), 150); } catch (e) { toast.error(errMsg(e)); }
  };
  return (
    <div className="min-h-screen bg-slate-100 p-6 print:bg-white print:p-0">
      <div className="no-print mx-auto mb-5 flex max-w-xl flex-wrap items-end gap-3 rounded-xl bg-white p-4 shadow-sm">
        <label className="text-xs font-medium text-slate-600">Template<select value={tpl} onChange={(e) => setTpl(e.target.value)} className="mt-1 block h-10 rounded-md border border-slate-300 px-2 text-sm" data-testid="pass-template">
          <option value="badge">Badge card (CR80)</option><option value="thermal">Thermal label 4×3"</option><option value="a4">A4 sheet</option></select></label>
        {reprint && <label className="flex-1 text-xs font-medium text-slate-600">Reprint reason (required)<input value={reason} onChange={(e) => setReason(e.target.value)} className="mt-1 block h-10 w-full rounded-md border border-slate-300 px-2 text-sm" placeholder="e.g. printer jam, lost pass" data-testid="pass-reprint-reason" /></label>}
        <Button className="h-10 bg-yellow-400 text-slate-900 hover:bg-yellow-300" disabled={reprint && !reason.trim()} onClick={doPrint} data-testid="pass-print-button"><Printer className="mr-1.5 h-4 w-4" />{reprint ? "Reprint" : "Print pass"}</Button>
        <Link to="/app/reception" className="text-sm text-slate-500 underline">Back to reception</Link>
        {p.print_log.length > 0 && <ul className="w-full border-t border-slate-100 pt-2 text-xs text-slate-500" data-testid="pass-print-log">{p.print_log.map((x, i) => <li key={i}>{x.kind === "reprint" ? "Reprinted" : "Printed"} {when(x.at)} by {x.by} ({x.template}){x.reason ? ` — ${x.reason}` : ""}</li>)}</ul>}
      </div>
      <div className="print-area flex justify-center"><PassCard p={p} photo={photo} template={tpl} /></div>
    </div>
  );
}

export function VerifyVisit() {
  const { token } = useParams();
  const [d, setD] = useState(null);
  const [err, setErr] = useState(null);
  useEffect(() => { axios.get(`${process.env.REACT_APP_BACKEND_URL}/api/public/visitor-pass/${token}`).then((r) => setD(r.data)).catch((e) => setErr(errMsg(e))); }, [token]);
  return (
    <div className="grid min-h-screen place-items-center bg-slate-50 p-6">
      <div className="w-full max-w-sm rounded-2xl bg-white p-6 text-center shadow" data-testid="visit-verify-result">
        {err && <p className="text-red-700">{err}</p>}
        {d && <>
          {d.valid ? <CheckCircle2 className="mx-auto h-14 w-14 text-emerald-600" /> : <XCircle className="mx-auto h-14 w-14 text-red-600" />}
          <p className={`mt-2 text-lg font-bold ${d.valid ? "text-emerald-700" : "text-red-700"}`} data-testid="visit-verify-status">{d.valid ? "Valid visitor pass" : `Not valid — ${d.status.replace("_", " ")}`}</p>
          <p className="mt-3 font-semibold">{d.visitor_name}</p><p className="text-sm text-slate-500">{d.company}</p>
          <p className="mt-2 text-sm">Host: {d.host_name} · {d.site_name}</p>
          <p className="text-sm">Valid until {when(d.valid_until)}</p>
          {d.permitted_areas && <p className="text-xs text-slate-500">Areas: {d.permitted_areas}</p>}
          <p className="mt-2 font-num text-xs text-slate-400">{d.pass_number}</p>
        </>}
      </div>
    </div>
  );
}

export function Kiosk() {
  const { api } = useApi();
  const [site, setSite] = useState(null);
  const [n, setN] = useState(0);
  useEffect(() => { api.get("/reception/settings").then((r) => setSite(r.data.site_token)).catch((e) => toast.error(errMsg(e))); }, [api]);
  if (!site) return <p className="p-10 text-sm text-slate-500">Starting kiosk…</p>;
  return <div className="min-h-screen bg-slate-50" data-testid="kiosk"><RegisterFlow key={n} site={site} kiosk onReset={() => setN((x) => x + 1)} /></div>;
}
