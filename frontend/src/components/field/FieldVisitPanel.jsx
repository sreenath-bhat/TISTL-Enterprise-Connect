import { useState } from "react";
import { toast } from "sonner";
import { Camera, MapPin, Phone, Play, Plus, Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { inputCls } from "@/components/common/FormDialog";
import { Panel } from "@/components/common/ui";
import SignaturePad from "@/components/field/SignaturePad";
import { errMsg, useApi, useFetch } from "@/lib/api";
import { openFile, uploadFile } from "@/lib/files";
import { fdatetime, inr } from "@/lib/format";

const where = () => new Promise((res) => {
  if (!navigator.geolocation) return res(null);
  navigator.geolocation.getCurrentPosition((p) => res({ lat: p.coords.latitude, lng: p.coords.longitude, accuracy: p.coords.accuracy }), () => res(null), { timeout: 6000 });
});

function Parts({ parts, setParts }) {
  const items = useFetch("/v1/items?limit=500&sort=name");
  return (
    <div className="space-y-2" data-testid="visit-parts">
      {parts.map((p, i) => (
        <div key={i} className="flex gap-2">
          <select className={`${inputCls} flex-1`} value={p.item_id} onChange={(e) => setParts(parts.map((x, j) => (j === i ? { ...x, item_id: e.target.value } : x)))} data-testid={`part-item-${i}`}>
            <option value="">Choose part…</option>
            {(items.data?.items || []).map((it) => <option key={it.id} value={it.id}>{it.sku} · {it.name}</option>)}
          </select>
          <input type="number" min="0.01" step="any" className={`${inputCls} w-20`} value={p.qty} onChange={(e) => setParts(parts.map((x, j) => (j === i ? { ...x, qty: e.target.value } : x)))} data-testid={`part-qty-${i}`} />
          <Button type="button" variant="ghost" size="icon" onClick={() => setParts(parts.filter((_, j) => j !== i))} data-testid={`part-remove-${i}`}><Trash2 className="h-4 w-4" /></Button>
        </div>
      ))}
      <Button type="button" size="sm" variant="outline" onClick={() => setParts([...parts, { item_id: "", qty: 1 }])} data-testid="part-add"><Plus className="mr-1 h-3.5 w-3.5" />Add part used</Button>
    </div>
  );
}

function CompleteForm({ rec, reload }) {
  const { api } = useApi();
  const [f, setF] = useState({ work_done: "", labour_hours: "", signer_name: rec.contact_name || "", customer_rating: "", customer_feedback: "" });
  const [parts, setParts] = useState([]);
  const [sig, setSig] = useState(null);
  const [photos, setPhotos] = useState([]);
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    if (!f.work_done.trim() || !f.signer_name.trim() || !sig) return toast.error("Work done, customer name and signature are required");
    setBusy(true);
    try {
      const s = await uploadFile(api, sig);
      const ph = [];
      for (const p of photos) ph.push((await uploadFile(api, p)).file_id);
      await api.post(`/v1/service_visits/${rec.id}/actions/complete`, { ...f, labour_hours: Number(f.labour_hours || 0), customer_rating: Number(f.customer_rating || 0),
        parts: parts.filter((p) => p.item_id).map((p) => ({ item_id: p.item_id, qty: Number(p.qty) })), signature_file_id: s.file_id, photo_file_ids: ph, location: await where() });
      toast.success("Visit completed and signed off");
      reload();
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  return (
    <Panel title="Finish the job" testid="visit-complete-form">
      <div className="space-y-4 p-4 sm:p-5">
        <label className="block space-y-1.5"><span className="text-xs font-medium text-slate-600">Work done *</span><textarea className={`${inputCls} min-h-24`} value={f.work_done} onChange={set("work_done")} data-testid="visit-work-done" /></label>
        <div><p className="mb-1.5 text-xs font-medium text-slate-600">Parts used</p><Parts parts={parts} setParts={setParts} /></div>
        <label className="block space-y-1.5"><span className="text-xs font-medium text-slate-600">Labour hours</span><input type="number" step="0.25" min="0" className={inputCls} value={f.labour_hours} onChange={set("labour_hours")} data-testid="visit-labour-hours" /></label>
        <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-md border border-slate-200 px-3 py-2 text-sm" data-testid="visit-photos-button">
          <Camera className="h-4 w-4" />{photos.length ? `${photos.length} photo(s) added` : "Add job photos"}
          <input type="file" accept="image/*" capture="environment" multiple className="hidden" data-testid="visit-photos-input" onChange={(e) => setPhotos([...photos, ...Array.from(e.target.files || [])].slice(0, 6))} />
        </label>
        <div className="rounded-lg bg-slate-50 p-3">
          <p className="mb-2 text-sm font-semibold text-slate-900">Customer sign-off</p>
          <label className="mb-3 block space-y-1.5"><span className="text-xs font-medium text-slate-600">Customer name *</span><input className={inputCls} value={f.signer_name} onChange={set("signer_name")} data-testid="visit-signer-name" /></label>
          <SignaturePad onChange={setSig} />
          <div className="mt-3 grid gap-3 sm:grid-cols-2">
            <label className="space-y-1.5"><span className="text-xs font-medium text-slate-600">Rating (1-5)</span>
              <select className={inputCls} value={f.customer_rating} onChange={set("customer_rating")} data-testid="visit-rating"><option value="">—</option>{[5, 4, 3, 2, 1].map((n) => <option key={n} value={n}>{n}</option>)}</select></label>
            <label className="space-y-1.5"><span className="text-xs font-medium text-slate-600">Customer feedback</span><input className={inputCls} value={f.customer_feedback} onChange={set("customer_feedback")} data-testid="visit-feedback" /></label>
          </div>
        </div>
        <Button className="h-12 w-full bg-yellow-400 text-base font-semibold text-slate-900 hover:bg-yellow-300" disabled={busy} onClick={submit} data-testid="visit-complete-button">{busy ? "Saving…" : "Complete & sign off"}</Button>
      </div>
    </Panel>
  );
}

function Done({ rec }) {
  const { api } = useApi();
  return (
    <Panel title="Job report" testid="visit-report">
      <div className="space-y-3 p-4 text-sm sm:p-5">
        <p className="whitespace-pre-wrap text-slate-800" data-testid="visit-report-work">{rec.work_done}</p>
        {rec.parts?.length > 0 && <ul className="space-y-1" data-testid="visit-report-parts">{rec.parts.map((p, i) => <li key={i} className="flex justify-between"><span>{p.qty} × {p.sku} {p.name}</span><span className="font-num">{inr(p.qty * p.rate)}</span></li>)}</ul>}
        <p className="text-slate-600">Labour: {rec.labour_hours || 0} h{rec.labour_rate ? ` @ ${inr(rec.labour_rate)}` : ""} · Started {fdatetime(rec.started_at)} · Completed {fdatetime(rec.completed_at)}</p>
        <p className="text-slate-600" data-testid="visit-report-signer">Signed by <strong>{rec.signer_name}</strong>{rec.customer_rating ? ` · rated ${rec.customer_rating}/5` : ""}{rec.customer_feedback ? ` · “${rec.customer_feedback}”` : ""}</p>
        <div className="flex flex-wrap gap-2">
          <Button size="sm" variant="outline" onClick={() => openFile(api, rec.signature_file_id)} data-testid="visit-open-signature">View signature</Button>
          {(rec.photo_file_ids || []).map((p, i) => <Button key={p} size="sm" variant="outline" onClick={() => openFile(api, p)} data-testid={`visit-open-photo-${i}`}>Photo {i + 1}</Button>)}
        </div>
      </div>
    </Panel>
  );
}

export default function FieldVisitPanel({ rec, reload }) {
  const { api, me } = useApi();
  const mine = rec.technician_id === me.user.user_id || ["admin", "support", "operations"].includes(me.user.role);
  const start = async () => {
    try { await api.post(`/v1/service_visits/${rec.id}/actions/start`, { location: await where() }); toast.success("Visit started"); reload(); } catch (e) { toast.error(errMsg(e)); }
  };
  return (
    <>
      <div className="grid gap-3 sm:grid-cols-2">
        {rec.site_address && <a className="flex items-center gap-2 rounded-lg border border-slate-200 bg-white p-3 text-sm hover:bg-yellow-50" target="_blank" rel="noreferrer" data-testid="visit-map-link"
          href={`https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(rec.site_address)}`}><MapPin className="h-4 w-4 text-yellow-600" />{rec.site_address}</a>}
        {rec.contact_phone && <a className="flex items-center gap-2 rounded-lg border border-slate-200 bg-white p-3 text-sm hover:bg-yellow-50" href={`tel:${rec.contact_phone}`} data-testid="visit-call-link"><Phone className="h-4 w-4 text-yellow-600" />{rec.contact_name} · {rec.contact_phone}</a>}
      </div>
      {rec.status === "scheduled" && mine && <Button className="h-12 w-full bg-yellow-400 text-base font-semibold text-slate-900 hover:bg-yellow-300" onClick={start} data-testid="visit-start-button"><Play className="mr-2 h-5 w-5" />Start visit (check in)</Button>}
      {rec.status === "in_progress" && mine && <CompleteForm rec={rec} reload={reload} />}
      {["completed", "invoiced"].includes(rec.status) && <Done rec={rec} />}
    </>
  );
}
