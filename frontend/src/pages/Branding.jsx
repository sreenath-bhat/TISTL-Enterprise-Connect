import { useEffect, useState } from "react";
import { toast } from "sonner";
import { ImageUp, RotateCcw, Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { PageHeader, Panel } from "@/components/common/ui";
import { inputCls } from "@/components/common/FormDialog";
import { errMsg, useApi } from "@/lib/api";
import { uploadFile } from "@/lib/files";
import { HEX, applyTheme, logoUrl } from "@/lib/theme";

const DEFAULTS = { theme_primary: "#FACC15", theme_sidebar: "#0B1220" };

function ColourInput({ k, labelText, value, onChange }) {
  return (
    <label className="block space-y-1.5">
      <span className="text-xs font-medium text-slate-600">{labelText}</span>
      <div className="flex items-center gap-2">
        <span className="h-9 w-9 shrink-0 rounded-md border border-slate-200" style={{ background: HEX.test(value) ? value : "transparent" }} data-testid={`${k}-swatch`} />
        <input className={`${inputCls} font-num uppercase`} value={value} maxLength={7} placeholder="#FACC15" data-testid={`${k}-input`}
          onChange={(e) => onChange(e.target.value.startsWith("#") ? e.target.value : `#${e.target.value}`)} />
      </div>
      {!HEX.test(value) && value && <span className="text-xs text-red-600" data-testid={`${k}-error`}>Use a 6-digit hex code, e.g. #FACC15</span>}
    </label>
  );
}

export default function Branding() {
  const { api, me, refreshMe } = useApi();
  const org = me.organization;
  const [form, setForm] = useState({ theme_primary: org.theme_primary || DEFAULTS.theme_primary, theme_sidebar: org.theme_sidebar || DEFAULTS.theme_sidebar });
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (HEX.test(form.theme_primary) && HEX.test(form.theme_sidebar)) applyTheme({ primary: form.theme_primary, sidebar: form.theme_sidebar }); }, [form]);
  useEffect(() => () => applyTheme({ primary: me.organization.theme_primary, sidebar: me.organization.theme_sidebar }), [me]);

  const save = async (changes, msg) => {
    setBusy(true);
    try { await api.patch("/organization", changes); await refreshMe(); toast.success(msg); } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  const onLogo = async (file) => {
    if (!file) return;
    if (!file.type.startsWith("image/") || file.size > 2 * 1024 * 1024) return toast.error("Logo must be an image under 2 MB");
    try { const f = await uploadFile(api, file); await save({ logo_file_id: f.file_id }, "Logo uploaded"); } catch (e) { toast.error(errMsg(e)); }
  };
  const valid = HEX.test(form.theme_primary) && HEX.test(form.theme_sidebar);
  return (
    <>
      <PageHeader eyebrow="Administration" title="Branding" subtitle="Set your company colours and logo. Everyone in your organisation sees them." />
      <div className="grid gap-6 lg:grid-cols-2">
        <Panel title="Theme colours" testid="branding-colours-panel">
          <div className="space-y-4 p-5">
            <ColourInput k="theme-primary" labelText="Primary colour (buttons, highlights)" value={form.theme_primary} onChange={(v) => setForm((s) => ({ ...s, theme_primary: v }))} />
            <ColourInput k="theme-sidebar" labelText="Sidebar colour" value={form.theme_sidebar} onChange={(v) => setForm((s) => ({ ...s, theme_sidebar: v }))} />
            <div className="flex flex-wrap gap-2 pt-2">
              <Button disabled={!valid || busy} onClick={() => save(form, "Theme saved")} className="bg-yellow-400 text-slate-900 hover:bg-yellow-300" data-testid="save-theme-button">Save colours</Button>
              <Button variant="outline" disabled={busy} onClick={() => { setForm(DEFAULTS); save({ theme_primary: "", theme_sidebar: "" }, "Default theme restored"); }} data-testid="reset-theme-button">
                <RotateCcw className="mr-1.5 h-4 w-4" />Reset to default
              </Button>
            </div>
          </div>
        </Panel>
        <Panel title="Company logo" testid="branding-logo-panel">
          <div className="space-y-4 p-5">
            <div className="flex items-center gap-2.5 rounded-lg bg-sidebar p-4" data-testid="logo-preview">
              <div className="grid h-8 w-8 place-items-center rounded-md bg-yellow-500 font-black text-slate-900">EC</div>
              <p className="text-sm font-bold text-white">Enterprise Connect</p>
              {org.logo_file_id ? <img src={logoUrl(org.logo_file_id)} alt="Company logo" className="h-8 w-8 rounded-md bg-white object-contain p-0.5" data-testid="logo-preview-image" />
                : <span className="text-xs text-slate-400">No logo uploaded</span>}
            </div>
            <p className="text-xs text-slate-500">Square PNG, JPG or SVG works best (shown at the same size as the app logo). Max 2 MB.</p>
            <div className="flex flex-wrap gap-2">
              <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-md bg-yellow-400 px-4 py-2 text-sm font-semibold text-slate-900 hover:bg-yellow-300" data-testid="upload-logo-button">
                <ImageUp className="h-4 w-4" />{org.logo_file_id ? "Replace logo" : "Upload logo"}
                <input type="file" accept="image/png,image/jpeg,image/svg+xml,image/webp" className="hidden" data-testid="logo-file-input" onChange={(e) => onLogo(e.target.files?.[0])} />
              </label>
              {org.logo_file_id && <Button variant="outline" disabled={busy} onClick={() => save({ logo_file_id: "" }, "Logo removed")} data-testid="remove-logo-button"><Trash2 className="mr-1.5 h-4 w-4" />Remove</Button>}
            </div>
          </div>
        </Panel>
      </div>
    </>
  );
}
