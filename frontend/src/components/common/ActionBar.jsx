import { useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from "@/components/ui/alert-dialog";
import FormDialog from "@/components/common/FormDialog";
import { errMsg, useApi } from "@/lib/api";

export default function ActionBar({ entity, record, actions = [], onDone, extraFields = {}, transform = {}, runOverride }) {
  const { api, me, refreshApprovals } = useApi();
  const [prompt, setPrompt] = useState(null);
  const [conflict, setConflict] = useState(null);
  const [confirm, setConfirm] = useState(null);
  const [result, setResult] = useState(null);
  const canWrite = me?.permissions?.[entity]?.write;
  const manager = ["admin", "operations"].includes(me?.user.role);
  const email = (me?.user.email || "").toLowerCase();
  const approver = ["admin", "hr"].includes(me?.user.role) || (record.manager_email && record.manager_email === email && record.employee_email !== email);
  const visible = actions.filter((a) => (!a.when || a.when(record, me)) && (!a.manager || manager) && (!a.approver || approver)
    && (!a.self || record.employee_email === email || ["admin", "hr"].includes(me?.user.role)) && (!a.roles || a.roles.includes(me?.user.role)));
  if (!canWrite || !visible.length) return null;

  const run = async (a, body = {}, fromDialog = false) => {
    try {
      const payload = transform[a.name] ? transform[a.name](body) : a.transform ? a.transform(body) : body;
      if (runOverride) {
        await runOverride(payload);
        onDone?.();
        return;
      }
      const r = await api.post(`/v1/${entity}/${record.id}/actions/${a.name}`, payload);
      toast.success(a.doneText || `${a.label} — done`);
      if (a.showResult) setResult(a.showResult(r.data));
      refreshApprovals();
      onDone?.(r.data);
    } catch (e) {
      if (e?.response?.status === 409 && a.conflict && !body.use_existing && !body.create_new) return setConflict({ a, msg: errMsg(e) });
      if (!fromDialog) toast.error(errMsg(e));
      throw e;
    }
  };
  const click = (a) => {
    if (a.prompt || a.fields || extraFields[a.name]) return setPrompt(a);
    if (a.confirm) return setConfirm(a);
    run(a).catch(() => {});
  };
  return (
    <div className="flex flex-wrap gap-2">
      {visible.map((a) => (
        <Button key={a.name} size="sm" data-testid={`action-${a.name}-button`} onClick={() => click(a)}
          variant={a.primary ? "default" : a.danger ? "destructive" : "outline"} className={a.primary ? "bg-yellow-400 hover:bg-yellow-300 text-slate-900" : ""}>
          {a.label}
        </Button>
      ))}
      {prompt && (
        <FormDialog open={!!prompt} onOpenChange={(o) => !o && setPrompt(null)} title={prompt.label} testid={`action-${prompt.name}`}
          fields={extraFields[prompt.name] || prompt.fields || [{ ...prompt.prompt, required: true, type: prompt.prompt.type || "textarea" }]} onSubmit={(b) => run(prompt, b, true)} />
      )}
      <AlertDialog open={!!result} onOpenChange={(o) => !o && setResult(null)}>
        <AlertDialogContent className="bg-white" data-testid="action-result-dialog">
          <AlertDialogHeader><AlertDialogTitle>{result?.title}</AlertDialogTitle><AlertDialogDescription>{result?.note}</AlertDialogDescription></AlertDialogHeader>
          <input readOnly value={result?.text || ""} onFocus={(e) => e.target.select()} className="w-full rounded-md border px-3 py-2 font-mono text-xs" data-testid="action-result-text" />
          <AlertDialogFooter>
            <Button variant="outline" onClick={() => navigator.clipboard?.writeText(result.text).then(() => toast.success("Link copied"))} data-testid="action-result-copy">Copy link</Button>
            <AlertDialogCancel data-testid="action-result-close">Close</AlertDialogCancel>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
      <AlertDialog open={!!conflict} onOpenChange={(o) => !o && setConflict(null)}>
        <AlertDialogContent className="bg-white" data-testid="conflict-dialog">
          <AlertDialogHeader><AlertDialogTitle>Possible duplicate</AlertDialogTitle><AlertDialogDescription>{conflict?.msg}</AlertDialogDescription></AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel data-testid="conflict-cancel">Cancel</AlertDialogCancel>
            <Button variant="outline" data-testid="conflict-create-new" onClick={() => { run(conflict.a, { create_new: true }).catch(() => {}); setConflict(null); }}>Create new</Button>
            <AlertDialogAction data-testid="conflict-use-existing" onClick={() => run(conflict.a, { use_existing: true }).catch(() => {})}>Link existing</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
      <AlertDialog open={!!confirm} onOpenChange={(o) => !o && setConfirm(null)}>
        <AlertDialogContent className="bg-white" data-testid="confirm-dialog">
          <AlertDialogHeader><AlertDialogTitle>{confirm?.label}</AlertDialogTitle><AlertDialogDescription>{confirm?.confirm}</AlertDialogDescription></AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel data-testid="confirm-cancel">Cancel</AlertDialogCancel>
            <AlertDialogAction data-testid="confirm-ok" onClick={() => run(confirm).catch(() => {})}>Confirm</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
