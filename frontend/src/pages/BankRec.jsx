import { useState } from "react";
import { toast } from "sonner";
import { Link } from "react-router-dom";
import { Link2, Sparkles, Upload, Wand2, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import DataTable from "@/components/common/DataTable";
import { ErrorNote, PageHeader, Panel, Stat } from "@/components/common/ui";
import { errMsg, useApi, useFetch } from "@/lib/api";
import { inr } from "@/lib/format";

function LineActions({ line, done, accounts }) {
  const { api } = useApi();
  const [sugg, setSugg] = useState(null);
  const run = async (fn, msg) => { try { await fn(); toast.success(msg); done(); } catch (e) { toast.error(errMsg(e)); } };
  if (line.status !== "unmatched") return <span className="text-xs text-slate-500">{line.payment_number || line.match_type}</span>;
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      {sugg === null ? (
        <Button size="sm" variant="outline" data-testid={`find-match-${line.id}`} onClick={async () => setSugg((await api.get(`/bank/lines/${line.id}/suggestions`)).data)}><Link2 className="mr-1 h-3.5 w-3.5" />Find match</Button>
      ) : sugg.length ? sugg.map((p) => (
        <Button key={p.id} size="sm" className="bg-yellow-400 text-slate-900 hover:bg-yellow-300" data-testid={`match-${line.id}-${p.number}`}
          onClick={() => run(() => api.post(`/bank/lines/${line.id}/match`, { payment_id: p.id }), `Matched to ${p.number}`)}>{p.number} · {p.party_name}</Button>
      )) : <span className="text-xs text-slate-500" data-testid={`no-match-${line.id}`}>No payment with this amount ±5 days</span>}
      <select className="h-8 rounded-md border border-slate-200 bg-white px-2 text-xs" defaultValue="" data-testid={`book-account-${line.id}`}
        onChange={(e) => e.target.value && run(async () => { const r = await api.post(`/bank/lines/${line.id}/book`, { account_code: e.target.value }); if (r.data.rule_suggestion) toast.info(`You've booked "${r.data.rule_suggestion.contains}" ${r.data.rule_suggestion.times} times — a rule is suggested above`); }, "Booked to ledger")}>
        <option value="">Book to account…</option>
        {accounts.map((a) => <option key={a.code} value={a.code}>{a.code} · {a.name}</option>)}
      </select>
      <Button size="sm" variant="ghost" data-testid={`make-rule-${line.id}`} onClick={() => {
        const text = window.prompt("Create a rule: book lines whose description contains…", (line.description || "").split(/\s+/).slice(0, 2).join(" "));
        if (!text) return;
        const code = window.prompt("…to ledger account code (e.g. 5200 salaries, 5300 rent, 5350 bank charges, 2300 statutory dues)", line.amount < 0 ? "5200" : "4300");
        if (code) run(async () => { await api.post("/v1/bank_rules", { name: `${text} → ${code}`, contains: text, account_code: code, direction: line.amount < 0 ? "out" : "in" }); await api.post("/bank/auto-match"); }, "Rule saved and applied");
      }}>Make rule</Button>
      <Button size="sm" variant="outline" data-testid={`book-${line.id}`}
        onClick={() => run(() => api.post(`/bank/lines/${line.id}/book`, { kind: line.amount < 0 ? "bank_charges" : "interest" }), "Booked to ledger")}>
        Book as {line.amount < 0 ? "bank charges" : "interest"}
      </Button>
    </div>
  );
}

function Suggestions({ data, done }) {
  const { api } = useApi();
  if (!data?.items?.length) return null;
  const act = async (fn, msg) => { try { await fn(); toast.success(msg); done(); } catch (e) { toast.error(errMsg(e)); } };
  return (
    <Panel title={<span className="flex items-center gap-2"><Sparkles className="h-4 w-4 text-yellow-600" />Suggested statement rules</span>} testid="rule-suggestions">
      {data.items.map((x) => (
        <div key={`${x.key}-${x.account_code}-${x.direction}`} className="flex flex-wrap items-center gap-3 border-b border-slate-100 px-4 py-3 text-sm last:border-0" data-testid={`rule-suggestion-${x.key.replace(/\s+/g, "-")}`}>
          <div className="min-w-0 flex-1">
            <p className="font-medium text-slate-900">Lines containing <span className="font-num rounded bg-slate-100 px-1">{x.contains}</span> → {x.account_code} · {x.account_name}</p>
            <p className="text-xs text-slate-500">You booked this {x.times} times by hand (money {x.direction}){x.waiting ? ` · ${x.waiting} waiting line(s) will be booked now` : ""}. e.g. {x.examples[0]}</p>
          </div>
          <Button size="sm" className="bg-yellow-400 text-slate-900 hover:bg-yellow-300" data-testid={`accept-suggestion-${x.key.replace(/\s+/g, "-")}`}
            onClick={() => act(async () => { await api.post("/v1/bank_rules", { name: x.name, contains: x.contains, account_code: x.account_code, direction: x.direction }); await api.post("/bank/auto-match"); }, "Rule created and applied")}>Create rule</Button>
          <Button size="sm" variant="ghost" data-testid={`dismiss-suggestion-${x.key.replace(/\s+/g, "-")}`}
            onClick={() => act(() => api.post("/bank/rule-suggestions/dismiss", { key: x.key, account_code: x.account_code, direction: x.direction }), "Suggestion dismissed")}><X className="h-4 w-4" /></Button>
        </div>
      ))}
    </Panel>
  );
}

export default function BankRec() {
  const { api } = useApi();
  const [tab, setTab] = useState("unmatched");
  const sum = useFetch("/bank/summary");
  const accts = useFetch("/bank/accounts");
  const lines = useFetch(`/v1/bank_lines?status=${tab}&limit=200&sort=-date`, [tab]);
  const sugg = useFetch("/bank/rule-suggestions");
  const reload = () => { sum.reload(); lines.reload(); sugg.reload(); };
  const onFile = async (file) => {
    if (!file) return;
    try { const r = await api.post("/bank/import", { csv: await file.text() }); toast.success(`${r.data.imported} lines imported, ${r.data.auto_matched} matched, ${r.data.rule_booked} booked by rules, ${r.data.skipped} skipped`); reload(); }
    catch (e) { toast.error(errMsg(e)); }
  };
  const s = sum.data;
  return (
    <>
      <PageHeader eyebrow="Finance & GST" title="Bank reconciliation" subtitle="Import your bank statement (CSV with date, description, amount or debit/credit, reference). Exact amount matches within 5 days are matched automatically; then your statement rules book the rest.">
        <Link to="/app/bank_rules" className="text-sm font-medium text-yellow-700 hover:underline" data-testid="bank-rules-link">Statement rules</Link>
        <Button variant="outline" data-testid="auto-match-button" onClick={async () => { try { const r = await api.post("/bank/auto-match"); toast.success(`${r.data.auto_matched} matched to payments, ${r.data.rule_booked} booked by rules`); reload(); } catch (e) { toast.error(errMsg(e)); } }}>
          <Wand2 className="mr-1.5 h-4 w-4" />Auto-match
        </Button>
        <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-md bg-yellow-400 px-4 py-2 text-sm font-semibold text-slate-900 hover:bg-yellow-300" data-testid="import-statement-button">
          <Upload className="h-4 w-4" />Import statement<input type="file" accept=".csv,text/csv" className="hidden" data-testid="import-statement-input" onChange={(e) => onFile(e.target.files?.[0])} />
        </label>
      </PageHeader>
      {sum.error && <ErrorNote text={sum.error} />}
      {s && (
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <Stat label="Book balance (1010)" value={inr(s.book_balance)} testid="bank-book-balance" accent />
          <Stat label="Unmatched lines" value={s.unmatched_lines} hint={inr(s.unmatched_amount)} testid="bank-unmatched" />
          <Stat label="Matched lines" value={s.matched_lines} testid="bank-matched" />
          <Stat label="Payments not on statement" value={s.unreconciled_payments} testid="bank-unreconciled-payments" />
        </div>
      )}
      <Suggestions data={sugg.data} done={reload} />
      <div className="flex gap-1">
        {["unmatched", "matched"].map((t) => (
          <button key={t} onClick={() => setTab(t)} data-testid={`bank-tab-${t}`}
            className={`rounded-full px-3.5 py-1.5 text-xs font-semibold ${tab === t ? "bg-slate-900 text-white" : "border border-slate-200 bg-white text-slate-600"}`}>{t === "unmatched" ? "To reconcile" : "Reconciled"}</button>
        ))}
      </div>
      <Panel testid="bank-lines-panel">
        <DataTable testid="bank-lines-table" rows={lines.data?.items || []} columns={[{ key: "date", type: "date" }, { key: "description" }, { key: "reference", mono: true },
          { key: "amount", type: "inr" }, { key: "_act", label: "Reconcile", render: (r) => <LineActions line={r} done={reload} accounts={accts.data || []} /> }]} />
      </Panel>
    </>
  );
}
