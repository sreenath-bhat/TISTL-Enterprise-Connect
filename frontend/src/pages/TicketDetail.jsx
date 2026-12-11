import { useState } from "react";
import { Lock, Star } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import FormDialog, { inputCls } from "@/components/common/FormDialog";
import { PageHeader, Panel, slaOf, StatusBadge } from "@/components/common/ui";
import { errMsg, useApi, useFetch } from "@/lib/api";
import { fdatetime, label } from "@/lib/format";
import { History } from "@/pages/RecordDetail";

export default function TicketDetail({ rec, reload }) {
  const { api, me } = useApi();
  const [msg, setMsg] = useState("");
  const [internal, setInternal] = useState(false);
  const [busy, setBusy] = useState(false);
  const [ask, setAsk] = useState(null);
  const agent = me.user.role !== "member";
  const kb = useFetch(me.permissions.kb_articles?.read ? `/v1/kb_articles?q=${encodeURIComponent(rec.category || rec.subject.split(" ")[0] || "")}&limit=3` : null);
  const act = async (name, body = {}) => {
    setBusy(true);
    try {
      await api.post(`/v1/tickets/${rec.id}/actions/${name}`, body);
      toast.success(name === "reply" ? "Reply sent" : label(name));
      if (name === "reply") setMsg("");
      reload();
    } catch (e) { toast.error(errMsg(e)); if (ask) throw e; } finally { setBusy(false); }
  };
  const sla = slaOf(rec);
  const closed = ["resolved", "closed"].includes(rec.status);
  return (
    <>
      <PageHeader eyebrow={`Ticket · ${rec.number}`} title={rec.subject} subtitle={[rec.account_name || "Unlinked customer", label(rec.channel), rec.queue].filter(Boolean).join(" · ")}>
        <StatusBadge value={rec.priority} testid="ticket-priority" />
        <StatusBadge value={rec.status} testid="ticket-status" />
        <StatusBadge value={sla} testid="ticket-sla" />
        {agent && !closed && (
          <>
            {rec.status === "open" && <Button size="sm" variant="outline" onClick={() => setAsk({ name: "pause", title: "Put on hold (SLA paused)", label: "What are you waiting for from the customer?" })} data-testid="ticket-pending-button">Waiting on customer</Button>}
            {rec.status === "pending" && <Button size="sm" variant="outline" disabled={busy} onClick={() => act("resume")} data-testid="ticket-resume-button">Resume SLA</Button>}
            <Button size="sm" className="bg-emerald-600 hover:bg-emerald-700" disabled={busy} onClick={() => act("resolve")} data-testid="ticket-resolve-button">Resolve</Button>
          </>
        )}
        {closed && <Button size="sm" variant="outline" onClick={() => setAsk({ name: "reopen", title: "Reopen ticket", label: "Why is it being reopened?" })} data-testid="ticket-reopen-button">Reopen</Button>}
        {rec.status === "resolved" && <Button size="sm" variant="outline" disabled={busy} onClick={() => act("close")} data-testid="ticket-close-button">Close</Button>}
        {ask && <FormDialog open onOpenChange={(o) => !o && setAsk(null)} title={ask.title} testid={`ticket-${ask.name}`} fields={[{ key: "reason", label: ask.label, type: "textarea", required: true }]}
          onSubmit={async (b) => { await act(ask.name, b); setAsk(null); }} />}
      </PageHeader>
      <div className="grid gap-6 lg:grid-cols-3">
        <div className="space-y-6 lg:col-span-2">
          <Panel title="Conversation" testid="ticket-thread">
            <div className="space-y-3 p-4 sm:p-5">
              <div className="rounded-lg bg-slate-50 p-3 text-sm text-slate-700">{rec.description || "No description"}</div>
              {(rec.thread || []).map((t) => (
                <div key={t.id} data-testid="ticket-thread-entry" className={`rounded-lg border p-3 text-sm ${t.internal ? "border-yellow-200 bg-yellow-50" : "border-slate-200 bg-white"}`}>
                  <div className="mb-1 flex items-center justify-between text-xs text-slate-500">
                    <span className="font-semibold text-slate-700">{t.author}{t.internal && <span className="ml-2 inline-flex items-center gap-1 text-yellow-700"><Lock className="h-3 w-3" />Internal note</span>}</span>
                    <span>{fdatetime(t.at)}</span>
                  </div>
                  <p className="whitespace-pre-wrap text-slate-800">{t.message}</p>
                </div>
              ))}
              {!closed && (
                <div className="space-y-2 pt-2">
                  <textarea data-testid="ticket-reply-input" rows={3} className={inputCls} value={msg} onChange={(e) => setMsg(e.target.value)} placeholder={internal ? "Internal note — never shown to customer" : "Write a reply…"} />
                  <div className="flex items-center justify-between">
                    {agent ? (
                      <label className="flex items-center gap-2 text-xs text-slate-600"><input data-testid="ticket-internal-toggle" type="checkbox" className="accent-yellow-600" checked={internal} onChange={(e) => setInternal(e.target.checked)} />Internal note</label>
                    ) : <span />}
                    <Button size="sm" disabled={busy || !msg.trim()} onClick={() => act("reply", { message: msg, internal })} className="bg-yellow-400 text-slate-900 hover:bg-yellow-300" data-testid="ticket-reply-submit">Send</Button>
                  </div>
                </div>
              )}
            </div>
          </Panel>
          <History items={rec._history} />
        </div>
        <div className="space-y-6">
          <Panel title="SLA">
            <dl className="space-y-3 p-4 text-sm">
              <div className="flex justify-between"><dt className="text-slate-500">First response due</dt><dd>{fdatetime(rec.first_response_due)}</dd></div>
              <div className="flex justify-between"><dt className="text-slate-500">First responded</dt><dd>{fdatetime(rec.first_response_at)}</dd></div>
              <div className="flex justify-between"><dt className="text-slate-500">Resolution due</dt><dd data-testid="ticket-resolution-due">{fdatetime(rec.resolution_due)}</dd></div>
              <div className="flex justify-between"><dt className="text-slate-500">Resolved</dt><dd>{fdatetime(rec.resolved_at)}</dd></div>
              <div className="flex justify-between"><dt className="text-slate-500">Clock</dt><dd data-testid="ticket-sla-calendar">{rec.sla_paused ? "Paused — waiting on customer" : rec.sla_calendar === "24x7" ? "24 × 7" : "Business hours"}</dd></div>
              {(rec.pause_log || []).map((p, i) => <p key={i} className="text-xs text-slate-500" data-testid={`ticket-pause-${i}`}>On hold {fdatetime(p.paused_at)}{p.resumed_at ? ` → ${fdatetime(p.resumed_at)}` : " (now)"} · {p.reason}</p>)}
              {(rec.reopen_log || []).map((p, i) => <p key={i} className="text-xs text-slate-500" data-testid={`ticket-reopen-${i}`}>Reopened {fdatetime(p.at)} by {p.by} ({p.policy === "restart" ? "fresh SLA" : "SLA continued"}) · {p.reason}</p>)}
            </dl>
          </Panel>
          {closed && (!agent || rec.created_by === me.user.user_id || me.user.role === "admin") && (
            <Panel title="Customer satisfaction">
              <div className="flex gap-1 p-4" data-testid="ticket-csat">
                {[1, 2, 3, 4, 5].map((n) => (
                  <button key={n} data-testid={`csat-star-${n}`} onClick={() => act("rate", { rating: n })} className={n <= (rec.csat || 0) ? "text-yellow-500" : "text-slate-300"}>
                    <Star className="h-6 w-6 fill-current" />
                  </button>
                ))}
              </div>
            </Panel>
          )}
          {kb.data?.items?.length > 0 && (
            <Panel title="Suggested articles">
              <ul className="divide-y divide-slate-100">
                {kb.data.items.map((a) => <li key={a.id} className="p-4 text-sm"><p className="font-medium text-slate-800">{a.title}</p><p className="mt-1 line-clamp-2 text-xs text-slate-500">{a.body}</p></li>)}
              </ul>
            </Panel>
          )}
        </div>
      </div>
    </>
  );
}
