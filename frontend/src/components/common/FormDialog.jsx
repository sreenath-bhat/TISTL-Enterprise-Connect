import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { errMsg, useApi } from "@/lib/api";
import { label } from "@/lib/format";

export const inputCls = "w-full rounded-md border border-slate-200 bg-white px-3 py-2 text-sm outline-none transition-colors focus:border-yellow-500 focus:ring-2 focus:ring-yellow-100";

const plain = (o) => o.name || o.title || o.number;
export function RefSelect({ entity, value, onChange, testid, required, display = plain, filter }) {
  const { api } = useApi();
  const [opts, setOpts] = useState([]);
  useEffect(() => {
    api.get(entity === "users" ? "/directory" : `/v1/${entity}?limit=500&sort=name`).then((r) => setOpts(r.data.items)).catch(() => setOpts([]));
  }, [api, entity]);
  return (
    <select data-testid={testid} className={inputCls} value={value || ""} required={required} onChange={(e) => onChange(e.target.value || null)}>
      <option value="">Select…</option>
      {opts.filter((o) => !filter || filter(o) || o.id === value).map((o) => <option key={o.id} value={o.id}>{display(o)}</option>)}
    </select>
  );
}

export function MultiRef({ entity, value, onChange, testid, exclude }) {
  const { api } = useApi();
  const [opts, setOpts] = useState([]);
  useEffect(() => { api.get(`/v1/${entity}?limit=500`).then((r) => setOpts(r.data.items)).catch(() => setOpts([])); }, [api, entity]);
  const [q, setQ] = useState("");
  const sel = value || [];
  const shown = opts.filter((o) => o.id !== exclude).filter((o) => sel.includes(o.id) || `${o.number || ""} ${o.title || o.name}`.toLowerCase().includes(q.toLowerCase())).slice(0, 30);
  return (
    <div className="rounded-md border border-slate-200" data-testid={testid}>
      <input className="w-full border-b border-slate-100 px-3 py-2 text-sm outline-none" placeholder="Search…" value={q} onChange={(e) => setQ(e.target.value)} data-testid={`${testid}-search`} />
      <div className="max-h-36 overflow-y-auto p-1">
        {shown.map((o) => (
          <label key={o.id} className="flex cursor-pointer items-center gap-2 rounded px-2 py-1 text-sm hover:bg-yellow-50">
            <input type="checkbox" className="h-3.5 w-3.5 accent-yellow-600" checked={sel.includes(o.id)} data-testid={`${testid}-opt-${o.number || o.id}`}
              onChange={(e) => onChange(e.target.checked ? [...sel, o.id] : sel.filter((x) => x !== o.id))} />
            <span className="truncate">{o.number ? `${o.number} · ` : ""}{o.title || o.name}</span>
          </label>
        ))}
        {!shown.length && <p className="px-2 py-1 text-xs text-slate-400">No matches</p>}
      </div>
    </div>
  );
}

export function Field({ f, value, onChange, prefix, recordId }) {
  const id = `${prefix}-${f.key.replace(/_/g, "-")}-input`;
  if (f.type === "checkbox")
    return (
      <label className="flex items-center gap-2 text-sm text-slate-700 sm:col-span-2">
        <input data-testid={id} type="checkbox" className="h-4 w-4 accent-yellow-600" checked={!!value} onChange={(e) => onChange(e.target.checked)} />
        {f.label || label(f.key)}
      </label>
    );
  let input;
  if (f.type === "file")
    input = <input data-testid={id} type="file" required={f.required} accept={f.accept || ".pdf,.png,.jpg,.jpeg,.doc,.docx,.xls,.xlsx,.ppt,.pptx,.txt"}
      className="block w-full text-sm file:mr-3 file:rounded-md file:border-0 file:bg-yellow-400 file:px-3 file:py-1.5 file:text-sm file:font-semibold file:text-slate-900"
      onChange={(e) => onChange(e.target.files?.[0] || null)} />;
  else if (f.type === "select")
    input = (
      <select data-testid={id} className={inputCls} value={value ?? ""} required={f.required}
        onChange={(e) => onChange(f.number ? Number(e.target.value) : e.target.value)}>
        <option value="">Select…</option>
        {f.options.map((o) => <option key={o} value={o}>{f.display?.[o] || (typeof o === "number" ? `${o}` : label(o))}</option>)}
      </select>
    );
  else if (f.type === "refs") input = <MultiRef testid={id} entity={f.entity} value={value} onChange={onChange} exclude={recordId} />;
  else if (f.type === "ref") input = <RefSelect testid={id} entity={f.entity} value={value} onChange={onChange} required={f.required} filter={f.filter} display={f.display || plain} />;
  else if (f.type === "textarea")
    input = <textarea data-testid={id} rows={4} className={inputCls} value={value ?? ""} required={f.required} onChange={(e) => onChange(e.target.value)} />;
  else
    input = (
      <input data-testid={id} className={inputCls} type={f.type === "number" ? "number" : f.type || "text"} step="any" value={value ?? ""}
        required={f.required} pattern={f.pattern} title={f.pattern ? "Format: 29ABCDE1234F1Z5" : undefined}
        onChange={(e) => onChange(f.type === "number" ? (e.target.value === "" ? "" : Number(e.target.value)) : e.target.value)} />
    );
  const Wrap = f.type === "refs" ? "div" : "label";
  return (
    <Wrap className={`block space-y-1.5 ${f.type === "textarea" || f.type === "refs" ? "sm:col-span-2" : ""}`}>
      <span className="text-xs font-medium text-slate-600">{f.label || label(f.key)}{f.required && <span className="text-yellow-600"> *</span>}</span>
      {input}
    </Wrap>
  );
}

export default function FormDialog({ open, onOpenChange, title, fields, initial, onSubmit, testid = "record" }) {
  const [form, setForm] = useState({});
  const [busy, setBusy] = useState(false);
  const { me } = useApi();
  useEffect(() => {
    if (open) setForm(initial || Object.fromEntries(fields.filter((f) => f.default !== undefined).map((f) => [f.key, f.default === "today" ? new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" }) : f.default])));
  }, [open, initial, fields]);
  const visible = fields.filter((f) => !f.roles || f.roles.includes(me?.user.role));
  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    try {
      await onSubmit(form);
      onOpenChange(false);
    } catch (err) {
      toast.error(errMsg(err));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[92vh] overflow-y-auto sm:max-w-2xl bg-white" data-testid={`${testid}-form-dialog`}>
        <DialogHeader><DialogTitle>{title}</DialogTitle></DialogHeader>
        <form onSubmit={submit} className="space-y-5">
          <div className="grid gap-4 sm:grid-cols-2">
            {visible.map((f) => <Field key={f.key} f={f} prefix={testid} recordId={initial?.id} value={form[f.key]} onChange={(v) => setForm((s) => ({ ...s, [f.key]: v }))} />)}
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)} data-testid={`${testid}-form-cancel`}>Cancel</Button>
            <Button type="submit" disabled={busy} className="bg-yellow-400 text-slate-900 hover:bg-yellow-300" data-testid={`${testid}-form-submit`}>{busy ? "Saving…" : "Save"}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
