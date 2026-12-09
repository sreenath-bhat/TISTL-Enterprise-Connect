import { useEffect, useState } from "react";
import { Plus, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { inputCls } from "@/components/common/FormDialog";
import { errMsg, useApi } from "@/lib/api";
import { inr } from "@/lib/format";

const empty = () => ({ account_code: "", debit: "", credit: "" });

export default function JournalForm({ open, onOpenChange, onSaved }) {
  const { api } = useApi();
  const [accounts, setAccounts] = useState([]);
  const [head, setHead] = useState({ date: new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" }), memo: "", reference: "" });
  const [lines, setLines] = useState([empty(), empty()]);
  useEffect(() => {
    if (open) api.get("/v1/ledger_accounts?limit=500&sort=code").then((r) => setAccounts(r.data.items)).catch(() => {});
  }, [open, api]);
  const used = lines.filter((l) => l.account_code);
  const dr = used.reduce((a, l) => a + Number(l.debit || 0), 0);
  const cr = used.reduce((a, l) => a + Number(l.credit || 0), 0);
  const balanced = dr > 0 && Math.abs(dr - cr) < 0.005;
  const set = (i, p) => setLines(lines.map((l, j) => (j === i ? { ...l, ...p } : l)));
  const save = async (e) => {
    e.preventDefault();
    try {
      const body = { ...head, lines: lines.filter((l) => l.account_code).map((l) => ({ ...l, account_name: accounts.find((a) => a.code === l.account_code)?.name, debit: Number(l.debit || 0), credit: Number(l.credit || 0) })) };
      const r = await api.post("/v1/journals", body);
      toast.success(`Draft ${r.data.number} saved`);
      onOpenChange(false);
      onSaved?.(r.data);
    } catch (err) { toast.error(errMsg(err)); }
  };
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[92vh] overflow-y-auto bg-white sm:max-w-3xl" data-testid="journal-form-dialog">
        <DialogHeader><DialogTitle>New journal entry</DialogTitle></DialogHeader>
        <form onSubmit={save} className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-3">
            <input data-testid="journal-date-input" type="date" required className={inputCls} value={head.date} onChange={(e) => setHead({ ...head, date: e.target.value })} />
            <input data-testid="journal-memo-input" required placeholder="Memo" className={`${inputCls} sm:col-span-2`} value={head.memo} onChange={(e) => setHead({ ...head, memo: e.target.value })} />
          </div>
          <div className="space-y-2">
            {lines.map((l, i) => (
              <div key={i} className="grid grid-cols-12 gap-2">
                <select data-testid={`journal-line-${i}-account`} className={`${inputCls} col-span-6`} value={l.account_code} onChange={(e) => set(i, { account_code: e.target.value })}>
                  <option value="">Account…</option>
                  {accounts.map((a) => <option key={a.code} value={a.code}>{a.code} · {a.name}</option>)}
                </select>
                <input data-testid={`journal-line-${i}-debit`} type="number" step="any" min="0" placeholder="Debit" className={`${inputCls} col-span-2 text-right font-num`} value={l.debit} onChange={(e) => set(i, { debit: e.target.value, credit: "" })} />
                <input data-testid={`journal-line-${i}-credit`} type="number" step="any" min="0" placeholder="Credit" className={`${inputCls} col-span-3 text-right font-num`} value={l.credit} onChange={(e) => set(i, { credit: e.target.value, debit: "" })} />
                <button type="button" className="col-span-1 text-slate-400 hover:text-red-600" onClick={() => setLines(lines.filter((_, j) => j !== i))} data-testid={`journal-line-${i}-remove`}><Trash2 className="h-4 w-4" /></button>
              </div>
            ))}
            <Button type="button" size="sm" variant="outline" onClick={() => setLines([...lines, empty()])} data-testid="journal-add-line"><Plus className="mr-1 h-4 w-4" />Line</Button>
          </div>
          <div className={`flex justify-end gap-6 rounded-md px-3 py-2 text-sm font-num ${balanced ? "bg-emerald-50 text-emerald-700" : "bg-yellow-50 text-yellow-800"}`} data-testid="journal-balance">
            <span>Dr {inr(dr)}</span><span>Cr {inr(cr)}</span><span>{balanced ? "Balanced" : `Difference ${inr(dr - cr)}`}</span>
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
            <Button type="submit" disabled={!balanced} className="bg-yellow-400 text-slate-900 hover:bg-yellow-300" data-testid="journal-save-button">Save draft</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
