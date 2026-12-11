import { useEffect, useState } from "react";
import { toast } from "sonner";
import { ImageUp, Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { ErrorNote, Loading, PageHeader, Panel } from "@/components/common/ui";
import { inputCls } from "@/components/common/FormDialog";
import { CardBack, CardFront } from "@/components/idcard/IdCard";
import { errMsg, useApi, useFetch } from "@/lib/api";
import { uploadFile } from "@/lib/files";
import { label } from "@/lib/format";

const SAMPLE = { employee_name: "Priya Raghavan", designation: "Senior Software Engineer", department_name: "Engineering", employee_number: "EMP-00042", blood_group: "B+",
  phone: "+91 98450 00000", emergency_contact: "Ravi · +91 98860 00000", valid_until: "2029-12-31", date_of_joining: "2024-06-03", number: "IDC-SAMPLE", token: "sample", status: "active" };

function Upload({ k, labelText, s, set }) {
  const { api } = useApi();
  const pick = async (file) => {
    if (!file) return;
    try { const f = await uploadFile(api, file); set({ ...s, [k]: f.file_id }); toast.success(`${labelText} uploaded — save to apply`); } catch (e) { toast.error(errMsg(e)); }
  };
  return (
    <div className="flex flex-wrap items-center gap-2">
      <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-md border border-slate-200 bg-white px-3 py-1.5 text-sm font-medium hover:bg-yellow-50" data-testid={`${k}-upload`}>
        <ImageUp className="h-4 w-4" />{s[k] ? `Replace ${labelText.toLowerCase()}` : `Upload ${labelText.toLowerCase()}`}
        <input type="file" accept="image/png,image/jpeg" className="hidden" data-testid={`${k}-input`} onChange={(e) => { pick(e.target.files?.[0]); e.target.value = ""; }} />
      </label>
      {s[k] && <Button size="sm" variant="ghost" onClick={() => set({ ...s, [k]: null })} data-testid={`${k}-remove`}><Trash2 className="mr-1 h-3.5 w-3.5" />Remove</Button>}
    </div>
  );
}

export default function IdCardDesign() {
  const { api } = useApi();
  const { data, error } = useFetch("/hr/id-card/settings");
  const [s, set] = useState(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (data) set(data); }, [data]);
  if (error) return <ErrorNote text={error} />;
  if (!s) return <Loading />;
  const save = async () => {
    setBusy(true);
    try { const r = await api.put("/hr/id-card/settings", s); set(r.data); toast.success("ID card design saved"); } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  const issueAll = async () => {
    try { const r = await api.post("/hr/id-cards/issue-missing"); toast.success(`${r.data.issued} ID cards issued`); } catch (e) { toast.error(errMsg(e)); }
  };
  const toggle = (f) => set({ ...s, fields: s.fields.includes(f) ? s.fields.filter((x) => x !== f) : [...s.fields, f] });
  return (
    <>
      <PageHeader eyebrow="People & HR" title="ID card design" subtitle="Upload your designed card artwork (PNG/JPG, CR80 card size 54 × 85.6 mm — 638 × 1011 px portrait or 1011 × 638 px landscape). Every new employee gets a digital card automatically; HR can print the physical card from the employee page.">
        <Button variant="outline" onClick={issueAll} data-testid="id-issue-missing-button">Issue cards to employees without one</Button>
        <Button className="bg-yellow-400 text-slate-900 hover:bg-yellow-300" disabled={busy} onClick={save} data-testid="id-design-save-button">Save design</Button>
      </PageHeader>
      <div className="grid gap-6 lg:grid-cols-[1fr_auto]">
        <Panel title="Design" testid="id-design-form">
          <div className="space-y-5 p-5 text-sm">
            <div className="space-y-2"><p className="font-medium text-slate-800">Front artwork</p><Upload k="template_file_id" labelText="Front design" s={s} set={set} />
              <p className="text-xs text-slate-500">Leave the area for the photo and text plain — details are printed on top. Without artwork a simple branded card is used.</p></div>
            <div className="space-y-2"><p className="font-medium text-slate-800">Back artwork (optional)</p><Upload k="back_file_id" labelText="Back design" s={s} set={set} /></div>
            <div className="grid gap-4 sm:grid-cols-3">
              <label className="space-y-1.5"><span className="text-xs font-medium text-slate-600">Orientation</span>
                <select className={inputCls} value={s.orientation} onChange={(e) => set({ ...s, orientation: e.target.value })} data-testid="id-orientation-select"><option value="portrait">Portrait</option><option value="landscape">Landscape</option></select></label>
              <label className="space-y-1.5"><span className="text-xs font-medium text-slate-600">Text colour</span>
                <input className={`${inputCls} font-num uppercase`} value={s.text_color} maxLength={7} onChange={(e) => set({ ...s, text_color: e.target.value })} data-testid="id-text-color-input" /></label>
              <label className="space-y-1.5"><span className="text-xs font-medium text-slate-600">Accent (no artwork)</span>
                <input className={`${inputCls} font-num uppercase`} value={s.accent_color} maxLength={7} onChange={(e) => set({ ...s, accent_color: e.target.value })} data-testid="id-accent-color-input" /></label>
              <label className="space-y-1.5"><span className="text-xs font-medium text-slate-600">Photo shape</span>
                <select className={inputCls} value={s.photo_shape} onChange={(e) => set({ ...s, photo_shape: e.target.value })} data-testid="id-photo-shape-select"><option value="rounded">Rounded square</option><option value="circle">Circle</option></select></label>
              <label className="space-y-1.5"><span className="text-xs font-medium text-slate-600">Valid for (years)</span>
                <input type="number" min={1} max={10} className={inputCls} value={s.validity_years} onChange={(e) => set({ ...s, validity_years: Number(e.target.value) })} data-testid="id-validity-input" /></label>
              <label className="flex items-center gap-2 pt-6"><input type="checkbox" className="h-4 w-4 accent-yellow-600" checked={s.wallet_enabled} onChange={(e) => set({ ...s, wallet_enabled: e.target.checked })} data-testid="id-wallet-checkbox" />Employees can keep the card on their phone</label>
              <label className="flex items-center gap-2 pt-6"><input type="checkbox" className="h-4 w-4 accent-yellow-600" checked={s.show_logo} onChange={(e) => set({ ...s, show_logo: e.target.checked })} data-testid="id-show-logo-checkbox" />Show company logo</label>
            </div>
            <div className="space-y-2"><p className="font-medium text-slate-800">Details on the card</p>
              <div className="flex flex-wrap gap-2">{s.available_fields.map((f) => (
                <label key={f} className={`cursor-pointer rounded-full border px-3 py-1 text-xs font-semibold ${s.fields.includes(f) ? "border-yellow-500 bg-yellow-100 text-slate-900" : "border-slate-200 text-slate-500"}`}>
                  <input type="checkbox" className="hidden" checked={s.fields.includes(f)} onChange={() => toggle(f)} data-testid={`id-field-${f}`} />{label(f === "number" ? "employee_id" : f)}
                </label>))}</div></div>
            <label className="block space-y-1.5"><span className="text-xs font-medium text-slate-600">Back of card text</span>
              <textarea className={`${inputCls} min-h-20`} value={s.back_text} onChange={(e) => set({ ...s, back_text: e.target.value })} data-testid="id-back-text-input" /></label>
          </div>
        </Panel>
        <Panel title="Live preview" testid="id-design-preview">
          <div className="flex flex-col items-center gap-4 p-5 sm:[zoom:1.4]">
            <CardFront card={SAMPLE} s={s} testid="id-preview-front" />
            <CardBack card={SAMPLE} s={s} testid="id-preview-back" />
          </div>
        </Panel>
      </div>
    </>
  );
}
