import { useState } from "react";
import { Plus, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { inputCls } from "@/components/common/FormDialog";
import { Panel } from "@/components/common/ui";
import { errMsg, useApi } from "@/lib/api";

const SPEC = {
  nominees: { title: "Nominees (PF / gratuity / insurance)", cols: [["name", "Name"], ["relation", "Relation"], ["dob", "Date of birth", "date"], ["share_pct", "Share %", "number"]] },
  family: { title: "Family members", cols: [["name", "Name"], ["relation", "Relation"], ["dob", "Date of birth", "date"], ["phone", "Phone"]] },
};

function ListEditor({ kind, rows, setRows, editable }) {
  const spec = SPEC[kind];
  const set = (i, k, v) => setRows(rows.map((r, j) => (j === i ? { ...r, [k]: v } : r)));
  return (
    <div className="space-y-2 p-4" data-testid={`${kind}-editor`}>
      <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">{spec.title}</p>
      {rows.length === 0 && <p className="text-sm text-slate-400">None added yet.</p>}
      {rows.map((r, i) => (
        <div key={i} className="grid grid-cols-2 gap-2 sm:grid-cols-[repeat(4,minmax(0,1fr))_auto]">
          {spec.cols.map(([k, l, t]) => (
            <input key={k} data-testid={`${kind}-${i}-${k}`} disabled={!editable} placeholder={l} type={t || "text"} className={inputCls} value={r[k] || ""}
              onChange={(e) => set(i, k, t === "number" ? Number(e.target.value) : e.target.value)} />
          ))}
          {editable && <button type="button" data-testid={`${kind}-${i}-remove`} onClick={() => setRows(rows.filter((_, j) => j !== i))} className="text-slate-400 hover:text-red-600"><Trash2 className="h-4 w-4" /></button>}
        </div>
      ))}
      {editable && <Button type="button" size="sm" variant="outline" data-testid={`${kind}-add`} onClick={() => setRows([...rows, {}])}><Plus className="mr-1 h-4 w-4" />Add</Button>}
    </div>
  );
}

export default function PeoplePanel({ rec, reload }) {
  const { api, me } = useApi();
  const [nominees, setNominees] = useState(rec.nominees || []);
  const [family, setFamily] = useState(rec.family || []);
  const [busy, setBusy] = useState(false);
  const editable = ["admin", "hr"].includes(me.user.role) || rec.email === (me.user.email || "").toLowerCase();
  const save = async () => {
    setBusy(true);
    try {
      await api.patch(`/v1/employees/${rec.id}`, { nominees, family, version: rec.version });
      toast.success("Nominee and family details saved");
      reload();
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  return (
    <Panel title="Nominees & family" testid="people-panel" action={editable && <Button size="sm" disabled={busy} onClick={save} data-testid="people-save-button">Save</Button>}>
      <ListEditor kind="nominees" rows={nominees} setRows={setNominees} editable={editable} />
      <div className="border-t border-slate-100" />
      <ListEditor kind="family" rows={family} setRows={setFamily} editable={editable} />
    </Panel>
  );
}
