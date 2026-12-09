import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { List } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import FormDialog from "@/components/common/FormDialog";
import { ErrorNote, Loading, PageHeader } from "@/components/common/ui";
import { errMsg, useApi, useFetch } from "@/lib/api";
import { compactInr, fdate, label } from "@/lib/format";

const STAGES = ["qualification", "needs_analysis", "proposal", "negotiation", "closed_won", "closed_lost"];

export default function DealsBoard() {
  const { api, me } = useApi();
  const nav = useNavigate();
  const { data, error, loading, reload } = useFetch("/v1/deals?limit=500");
  const [drag, setDrag] = useState(null);
  const [losing, setLosing] = useState(null);
  if (error) return <ErrorNote text={error} />;
  if (loading && !data) return <Loading />;
  const canWrite = me.permissions.deals?.write;
  const move = async (deal, stage) => {
    if (!canWrite || deal.stage === stage) return;
    try {
      if (stage === "closed_won") await api.post(`/v1/deals/${deal.id}/actions/win`, {});
      else if (stage === "closed_lost") return setLosing(deal);
      else await api.patch(`/v1/deals/${deal.id}`, { stage, version: deal.version });
      toast.success(`Moved to ${label(stage)}`);
      reload();
    } catch (e) {
      toast.error(errMsg(e));
    }
  };
  const deals = data.items;
  return (
    <>
      <PageHeader eyebrow="CRM & Sales" title="Pipeline board" subtitle="Drag a deal to change its stage. Won deals create a delivery project automatically.">
        <Button variant="outline" asChild data-testid="deals-list-link"><Link to="/app/deals"><List className="mr-1.5 h-4 w-4" />List view</Link></Button>
      </PageHeader>
      <div className="flex snap-x gap-4 overflow-x-auto pb-4 scroll-thin" data-testid="deals-board">
        {STAGES.map((s) => {
          const col = deals.filter((d) => d.stage === s);
          return (
            <div key={s} data-testid={`board-column-${s}`} onDragOver={(e) => e.preventDefault()} onDrop={() => drag && move(drag, s)}
              className={`min-w-[240px] flex-1 snap-start rounded-xl border p-3 ${s === "closed_won" ? "border-emerald-200 bg-emerald-50/50" : s === "closed_lost" ? "border-red-100 bg-red-50/40" : "border-slate-200 bg-slate-100/60"}`}>
              <div className="mb-3 flex items-baseline justify-between">
                <p className="text-xs font-semibold uppercase tracking-wider text-slate-600">{label(s)}</p>
                <p className="font-num text-xs text-slate-500">{col.length} · {compactInr(col.reduce((a, d) => a + d.amount, 0))}</p>
              </div>
              <div className="space-y-2.5">
                {col.map((d) => (
                  <div key={d.id} draggable={canWrite && !d.stage.startsWith("closed")} onDragStart={() => setDrag(d)} onClick={() => nav(`/app/deals/${d.id}`)}
                    data-testid={`deal-card-${d.number}`}
                    className="cursor-grab rounded-lg border border-slate-200 bg-white p-3.5 shadow-sm transition-shadow hover:shadow active:cursor-grabbing">
                    <p className="text-sm font-semibold leading-snug text-slate-900">{d.name}</p>
                    <p className="mt-0.5 text-xs text-slate-500">{d.account_name}</p>
                    <div className="mt-3 flex items-center justify-between">
                      <span className="font-num text-sm font-bold text-slate-900">{compactInr(d.amount)}</span>
                      <span className="text-[11px] text-slate-500">{d.probability}% · {fdate(d.close_date)}</span>
                    </div>
                    {!d.stage.startsWith("closed") && canWrite && (
                      <select data-testid={`deal-stage-select-${d.number}`} onClick={(e) => e.stopPropagation()} value={d.stage} onChange={(e) => move(d, e.target.value)}
                        className="mt-2 w-full rounded border border-slate-200 bg-slate-50 px-2 py-1 text-xs">
                        {STAGES.map((x) => <option key={x} value={x}>{label(x)}</option>)}
                      </select>
                    )}
                  </div>
                ))}
              </div>
            </div>
          );
        })}
      </div>
      <FormDialog open={!!losing} onOpenChange={(o) => !o && setLosing(null)} title={`Mark ${losing?.name || "deal"} as lost`} testid="deal-lose"
        fields={[{ key: "loss_reason", label: "Loss reason", type: "textarea", required: true }]}
        onSubmit={async (f) => { await api.post(`/v1/deals/${losing.id}/actions/lose`, f); toast.success("Deal marked lost"); reload(); }} />
    </>
  );
}
