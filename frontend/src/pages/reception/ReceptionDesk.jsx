import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { QRCodeSVG } from "qrcode.react";
import { toast } from "sonner";
import { LogOut, MonitorSmartphone, Printer, RefreshCw, Settings2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { inputCls } from "@/components/common/FormDialog";
import { PageHeader, Panel, StatusBadge } from "@/components/common/ui";
import SelfieCamera from "@/components/reception/SelfieCamera";
import { usePhoto } from "@/pages/reception/PassPrint";
import { errMsg, useApi, useFetch } from "@/lib/api";

const LANES = [["Waiting for host", (v) => v.status === "pending_approval"], ["Ready to verify", (v) => v.status === "approved"],
  ["On site", (v) => v.status === "checked_in" || (v.status === "expired" && v.checked_in_at && !v.checked_out_at)], ["Left today", (v) => v.status === "checked_out"]];

function Verify({ v, reload, close }) {
  const { api } = useApi();
  const nav = useNavigate();
  const photo = usePhoto(api, v.id, !!v.photo_file_id);
  const [cam, setCam] = useState(false);
  const [b, setB] = useState({ id_type: "", id_last4: "", photo_matches: false, visual_id_check: false, no_photo_reason: v.photo_skipped_reason || "", valid_hours: "", permitted_areas: "" });
  const act = async (name, body = {}) => {
    try { await api.post(`/v1/visitors/${v.id}/actions/${name}`, body); toast.success("Done"); reload(); return true; } catch (e) { toast.error(errMsg(e)); reload(); return false; }
  };
  const desk = async (blob) => {
    try { const fd = new FormData(); fd.append("file", blob, "photo.jpg"); await api.post(`/reception/visitors/${v.id}/photo`, fd); toast.success("Photo saved"); setCam(false); reload(); } catch (e) { toast.error(errMsg(e)); }
  };
  const checkin = async () => { if (await act("verify_checkin", { ...b, valid_hours: b.valid_hours || undefined })) nav(`/print/visitor-pass/${v.id}`); };
  const set = (k) => (e) => setB({ ...b, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value });
  const onSite = LANES[2][1](v);
  return (
    <Panel title={`${v.visitor_name} · ${v.number}`} testid="reception-visitor" action={<button className="text-sm text-slate-500" onClick={close} data-testid="reception-close">Close</button>}>
      <div className="grid gap-5 p-5 text-sm md:grid-cols-[220px_1fr]">
        <div className="space-y-2">
          <div className="aspect-square overflow-hidden rounded-xl bg-slate-100" data-testid="reception-photo">{photo ? <img src={photo} alt="Visitor" className="h-full w-full object-cover" /> : <p className="grid h-full place-items-center p-3 text-center text-xs text-slate-500">{v.photo_skipped_reason ? `No photo: ${v.photo_skipped_reason}` : "No photo yet"}</p>}</div>
          {["pending_approval", "approved"].includes(v.status) && <Button size="sm" variant="outline" className="w-full" onClick={() => setCam(!cam)} data-testid="reception-webcam-toggle">{v.photo_file_id ? "Retake with webcam" : "Take photo with webcam"}</Button>}
        </div>
        <div className="space-y-3">
          <p><StatusBadge value={v.status} /> <span className="ml-2 text-slate-600">{v.company} · meeting <strong>{v.host_name}</strong> — {v.purpose}</span></p>
          <p className="text-xs text-slate-500">Phone {v.phone} · via {v.channel || "staff"}{v.photo_retakes ? ` · ${v.photo_retakes} retake(s)` : ""}{v.pass_number ? ` · Pass ${v.pass_number}` : ""}</p>
          {cam && <SelfieCamera assisted onConfirm={desk} />}
          {v.status === "pending_approval" && <div className="flex gap-2"><Button size="sm" onClick={() => act("approve")} data-testid="reception-approve">Approve on host's behalf</Button><Button size="sm" variant="outline" className="text-red-700" onClick={() => act("reject", { reason: "Rejected at reception" })} data-testid="reception-reject">Reject</Button></div>}
          {v.status === "approved" && (
            <div className="space-y-2 rounded-lg bg-slate-50 p-3" data-testid="reception-verify-form">
              {v.photo_file_id ? <label className="flex items-center gap-2 font-medium"><input type="checkbox" className="h-4 w-4 accent-yellow-600" checked={b.photo_matches} onChange={set("photo_matches")} data-testid="verify-photo-matches" />Photo matches the person at the desk</label>
                : <>
                  <input className={inputCls} placeholder="Why no photo? (e.g. camera failed)" value={b.no_photo_reason} onChange={set("no_photo_reason")} data-testid="verify-no-photo-reason" />
                  <label className="flex items-center gap-2 font-medium"><input type="checkbox" className="h-4 w-4 accent-yellow-600" checked={b.visual_id_check} onChange={set("visual_id_check")} data-testid="verify-visual-id" />I checked a photo ID in person</label>
                </>}
              <div className="grid gap-2 sm:grid-cols-2">
                <select className={inputCls} value={b.id_type} onChange={set("id_type")} data-testid="verify-id-type"><option value="">ID shown (optional)</option>{["aadhaar", "driving_licence", "passport", "voter_id", "company_id", "pan", "other"].map((o) => <option key={o} value={o}>{o.replace("_", " ")}</option>)}</select>
                <input className={inputCls} maxLength={4} placeholder="Last 4 of ID only" value={b.id_last4} onChange={set("id_last4")} data-testid="verify-id-last4" />
                <input className={inputCls} placeholder="Permitted areas (default from settings)" value={b.permitted_areas} onChange={set("permitted_areas")} data-testid="verify-areas" />
                <input className={inputCls} type="number" min="1" max="24" placeholder="Valid for hours (default)" value={b.valid_hours} onChange={set("valid_hours")} data-testid="verify-hours" />
              </div>
              <Button className="bg-yellow-400 text-slate-900 hover:bg-yellow-300" onClick={checkin} data-testid="reception-checkin">Verify, check in & print pass</Button>
            </div>
          )}
          {onSite && <div className="flex flex-wrap gap-2">
            <Button size="sm" asChild className="bg-slate-900 text-yellow-400 hover:bg-slate-800"><Link to={`/print/visitor-pass/${v.id}`} data-testid="reception-print"><Printer className="mr-1 h-4 w-4" />{v.print_count ? `Reprint (${v.print_count} printed)` : "Print pass"}</Link></Button>
            <Button size="sm" variant="outline" onClick={() => act("check_out", { gate: "Reception" })} data-testid="reception-checkout"><LogOut className="mr-1 h-4 w-4" />Check out</Button>
            {v.status === "expired" && <span className="text-xs font-semibold text-red-700">Pass expired — visitor still on site</span>}
          </div>}
          {["pending_approval", "approved"].includes(v.status) && <button className="text-xs text-red-700 underline" onClick={() => act("cancel")} data-testid="reception-cancel">Cancel visit</button>}
        </div>
      </div>
    </Panel>
  );
}

function SettingsPanel() {
  const { api } = useApi();
  const { data, reload } = useFetch("/reception/settings");
  const [f, setF] = useState(null);
  if (!data) return null;
  const s = f || data;
  const save = async (extra = {}) => { try { await api.put("/reception/settings", { ...s, ...extra }); toast.success("Reception settings saved"); setF(null); reload(); } catch (e) { toast.error(errMsg(e)); } };
  const set = (k) => (e) => setF({ ...s, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value });
  const poster = `${window.location.origin}/visit/${data.site_token}`;
  return (
    <Panel title="Reception settings" testid="reception-settings">
      <div className="grid gap-5 p-5 text-sm lg:grid-cols-[1fr_220px]">
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="space-y-1"><span className="text-xs text-slate-500">Host approval</span><select className={inputCls} value={s.host_approval} onChange={set("host_approval")} data-testid="rs-host-approval">
            <option value="none">Not needed — host is notified, reception verifies</option><option value="walk_ins">Walk-ins only (pre-registered skip)</option><option value="all">Every visit</option></select></label>
          <label className="space-y-1"><span className="text-xs text-slate-500">Pass template</span><select className={inputCls} value={s.pass_template} onChange={set("pass_template")} data-testid="rs-template"><option value="badge">Badge card (CR80)</option><option value="thermal">Thermal 4×3"</option><option value="a4">A4</option></select></label>
          {[["photo_retention_days", "Keep photos (days after visit)"], ["pass_validity_hours", "Pass valid for (hours)"], ["kiosk_timeout_seconds", "Kiosk resets after idle (seconds)"]].map(([k, l]) =>
            <label key={k} className="space-y-1"><span className="text-xs text-slate-500">{l}</span><input type="number" className={inputCls} value={s[k]} onChange={set(k)} data-testid={`rs-${k}`} /></label>)}
          {[["site_name", "Site name on pass"], ["reception_contact", "Reception contact"], ["permitted_areas", "Default permitted areas"], ["instructions", "Instructions on pass"]].map(([k, l]) =>
            <label key={k} className="space-y-1"><span className="text-xs text-slate-500">{l}</span><input className={inputCls} value={s[k] || ""} onChange={set(k)} data-testid={`rs-${k}`} /></label>)}
          <label className="flex items-center gap-2"><input type="checkbox" className="h-4 w-4 accent-yellow-600" checked={s.require_photo} onChange={set("require_photo")} data-testid="rs-require-photo" />Photo required (or a recorded reason + in-person ID check)</label>
          <div><Button onClick={() => save()} className="bg-yellow-400 text-slate-900 hover:bg-yellow-300" data-testid="rs-save">Save settings</Button></div>
        </div>
        <div className="space-y-2 text-center" data-testid="reception-poster">
          <QRCodeSVG value={poster} size={160} className="mx-auto" />
          <p className="text-xs text-slate-500">Print this QR at reception so visitors can register on their own phones.</p>
          <a href={poster} target="_blank" rel="noreferrer" className="block break-all text-xs text-yellow-700 underline" data-testid="reception-poster-link">{poster}</a>
          <Button size="sm" variant="outline" onClick={() => window.confirm("Old QR posters will stop working. Continue?") && save({ rotate_site_token: true })} data-testid="reception-rotate"><RefreshCw className="mr-1 h-3.5 w-3.5" />New QR code</Button>
        </div>
      </div>
    </Panel>
  );
}

export default function ReceptionDesk() {
  const { data, reload } = useFetch("/reception/queue");
  const [sel, setSel] = useState(null);
  const [cfg, setCfg] = useState(false);
  const items = data?.items || [];
  const cur = sel && items.find((x) => x.id === sel);
  return (
    <>
      <PageHeader eyebrow="Facilities" title="Reception" subtitle="Visitors registered at the kiosk, by QR or by host invite. Verify, check in, print the photo pass and check out.">
        <Button variant="outline" size="sm" asChild><Link to="/reception/kiosk" target="_blank" data-testid="reception-kiosk-link"><MonitorSmartphone className="mr-1 h-4 w-4" />Open kiosk</Link></Button>
        <Button variant="outline" size="sm" onClick={() => setCfg(!cfg)} data-testid="reception-settings-toggle"><Settings2 className="mr-1 h-4 w-4" />Settings & QR poster</Button>
        <Button variant="outline" size="sm" onClick={reload} data-testid="reception-refresh"><RefreshCw className="h-4 w-4" /></Button>
      </PageHeader>
      {cfg && <SettingsPanel />}
      {cur && <Verify key={`${cur.id}-${cur.version}`} v={cur} reload={reload} close={() => setSel(null)} />}
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
        {LANES.map(([title, test]) => {
          const rows = items.filter(test);
          return (
            <Panel key={title} title={`${title} (${rows.length})`} testid={`lane-${title.toLowerCase().replace(/ /g, "-")}`}>
              <ul className="divide-y divide-slate-100">
                {rows.map((v) => (
                  <li key={v.id}><button className={`w-full px-4 py-3 text-left hover:bg-yellow-50 ${sel === v.id ? "bg-yellow-50" : ""}`} onClick={() => setSel(v.id)} data-testid={`reception-row-${v.number}`}>
                    <p className="font-semibold text-slate-900">{v.visitor_name}</p>
                    <p className="text-xs text-slate-500">{v.company || "—"} · {v.host_name}{v.photo_file_id ? "" : " · no photo"}</p>
                  </button></li>
                ))}
                {!rows.length && <li className="px-4 py-6 text-center text-xs text-slate-400">Nobody here</li>}
              </ul>
            </Panel>
          );
        })}
      </div>
    </>
  );
}
