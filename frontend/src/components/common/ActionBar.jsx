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
  const canWrite = me?.permissions?.[entity]?.write;
  const manager = ["admin", "operations"].includes(me?.user.role);
  const visible = actions.filter((a) => (!a.when || a.when(record)) && (!a.manager || manager));
  if (!canWrite || !visible.length) return null;

  const run = async (a, body = {}, fromDialog = false) => {
    try {
      const payload = transform[a.name] ? transform[a.name](body) : body;
      if (runOverride) {
        await runOverride(payload);
        onDone?.();
        return;
      }
      const r = await api.post(`/v1/${entity}/${record.id}/actions/${a.name}`, payload);
      toast.success(`${a.label} — done`);
      refreshApprovals();
      onDone?.(r.data);
    } catch (e) {
      if (e?.response?.status === 409 && a.conflict && !body.use_existing && !body.create_new) return setConflict({ a, msg: errMsg(e) });
      if (!fromDialog) toast.error(errMsg(e));
      throw e;
    }
  };
  const click = (a) => {
    if (a.prompt || extraFields[a.name]) return setPrompt(a);
    if (a.confirm) return setConfirm(a);
    run(a).catch(() => {});
  };
  return (
    <div className="flex flex-wrap gap-2">
      {visible.map((a) => (
        <Button key={a.name} size="sm" data-testid={`action-${a.name}-button`} onClick={() => click(a)}
          variant={a.primary ? "default" : a.danger ? "destructive" : "outline"} className={a.primary ? "bg-amber-600 hover:bg-amber-700 text-white" : ""}>
          {a.label}
        </Button>
      ))}
      {prompt && (
        <FormDialog open={!!prompt} onOpenChange={(o) => !o && setPrompt(null)} title={prompt.label} testid={`action-${prompt.name}`}
          fields={extraFields[prompt.name] || [{ ...prompt.prompt, required: true, type: prompt.prompt.type || "textarea" }]} onSubmit={(b) => run(prompt, b, true)} />
      )}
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
