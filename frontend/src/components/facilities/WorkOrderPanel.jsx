import { useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { inputCls } from "@/components/common/FormDialog";
import { Panel } from "@/components/common/ui";
import { errMsg, useApi, useFetch } from "@/lib/api";
import { fdatetime } from "@/lib/format";

function Spares({ rec, reload }) {
  const { api } = useApi();
  const items = useFetch("/v1/items?limit=500&sort=name");
  const whs = useFetch("/v1/warehouses?limit=50");
  const [f, setF] = useState({ item_id: "", warehouse_id: "", qty: 1 });
  const add = async () => {
    try { await api.post(`/v1/work_orders/${rec.id}/actions/consume_spares`, { ...f, qty: Number(f.qty) }); toast.success("Spare issued from stock"); setF({ ...f, item_id: "", qty: 1 }); reload(); } catch (e) { toast.error(errMsg(e)); }
  };
  return (
    <div className="flex flex-wrap gap-2" data-testid="wo-spares-form">
      <select className={`${inputCls} flex-1`} value={f.item_id} onChange={(e) => setF({ ...f, item_id: e.target.value })} data-testid="wo-spare-item"><option value="">Spare part…</option>{(items.data?.items || []).map((i) => <option key={i.id} value={i.id}>{i.sku} · {i.name}</option>)}</select>
      <select className={`${inputCls} w-48`} value={f.warehouse_id} onChange={(e) => setF({ ...f, warehouse_id: e.target.value })} data-testid="wo-spare-warehouse"><option value="">From store…</option>{(whs.data?.items || []).map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}</select>
      <input type="number" min="0.01" step="any" className={`${inputCls} w-20`} value={f.qty} onChange={(e) => setF({ ...f, qty: e.target.value })} data-testid="wo-spare-qty" />
      <Button size="sm" variant="outline" disabled={!f.item_id || !f.warehouse_id} onClick={add} data-testid="wo-spare-add">Use spare</Button>
    </div>
  );
}

export default function WorkOrderPanel({ rec, reload }) {
  const { api } = useApi();
  const [checks, setChecks] = useState(() => (rec.checklist || []).map((item) => ({ item, ok: false })));
  const [safety, setSafety] = useState(false);
  const [notes, setNotes] = useState("");
  const inspect = async () => {
    try {
      const r = await api.post(`/v1/work_orders/${rec.id}/actions/inspect`, { checks, safety_ok: safety, notes });
      r.data.status === "inspected" ? toast.success("Inspection passed — you can close the work order") : toast.warning("Inspection failed — a follow-up task was created");
      reload();
    } catch (e) { toast.error(errMsg(e)); }
  };
  return (
    <Panel title="Maintenance work" testid="wo-panel">
      <div className="space-y-4 p-5 text-sm">
        {rec.spares?.length > 0 && <ul className="space-y-1" data-testid="wo-spares-list">{rec.spares.map((s, i) => <li key={i}>{s.qty} × {s.sku} {s.name} <span className="text-slate-400">from {s.warehouse_name}</span></li>)}</ul>}
        {rec.status === "in_progress" && <Spares rec={rec} reload={reload} />}
        {rec.status === "in_progress" && (
          <div className="space-y-2 rounded-lg bg-slate-50 p-3" data-testid="wo-inspect-form">
            <p className="font-semibold text-slate-900">Inspection before closing</p>
            {checks.map((c, i) => (
              <label key={c.item} className="flex items-center gap-2"><input type="checkbox" className="h-4 w-4 accent-yellow-600" checked={c.ok} data-testid={`wo-check-${i}`}
                onChange={(e) => setChecks(checks.map((x, j) => (j === i ? { ...x, ok: e.target.checked } : x)))} />{c.item}</label>
            ))}
            <label className="flex items-center gap-2 font-medium text-red-800"><input type="checkbox" className="h-4 w-4 accent-red-600" checked={safety} onChange={(e) => setSafety(e.target.checked)} data-testid="wo-safety" />Safety check passed (isolation removed, area safe)</label>
            <textarea className={`${inputCls} min-h-16`} placeholder="Inspection notes" value={notes} onChange={(e) => setNotes(e.target.value)} data-testid="wo-inspect-notes" />
            <Button size="sm" className="bg-yellow-400 text-slate-900 hover:bg-yellow-300" onClick={inspect} data-testid="wo-inspect-button">Record inspection</Button>
          </div>
        )}
        {(rec.inspections || []).map((x, i) => <p key={i} className={x.passed ? "text-emerald-700" : "text-red-700"} data-testid={`wo-inspection-${i}`}>{x.passed ? "Passed" : "Failed"} · {x.by} · {fdatetime(x.at)}{x.notes ? ` — ${x.notes}` : ""}</p>)}
        {rec.downtime_hours !== undefined && <p className="text-slate-600">Downtime: {rec.downtime_hours} h</p>}
      </div>
    </Panel>
  );
}

export function ShipPanel({ rec, reload }) {
  const { api, me } = useApi();
  const whs = useFetch("/v1/warehouses?limit=50");
  const [qty, setQty] = useState({});
  const [wh, setWh] = useState(rec.warehouse_id || "");
  if (rec.status !== "confirmed" || !["admin", "operations"].includes(me.user.role)) return null;
  const left = rec.lines.map((l) => Math.max(0, l.qty - (l.shipped_qty || 0)));
  const ship = async () => {
    const lines = Object.entries(qty).filter(([, q]) => Number(q) > 0).map(([i, q]) => ({ line_index: Number(i), qty: Number(q) }));
    try { const r = await api.post("/v1/shipments", { sales_order_id: rec.id, warehouse_id: wh, lines: lines.length ? lines : undefined }); toast.success(`Shipment ${r.data.number} packed`); setQty({}); reload(); } catch (e) { toast.error(errMsg(e)); }
  };
  return (
    <Panel title="Ship this order" testid="ship-panel" className="no-print">
      <div className="space-y-2 p-5 text-sm">
        {rec.lines.map((l, i) => (
          <div key={i} className="flex items-center gap-3"><span className="flex-1 truncate">{l.description || l.sku}</span><span className="text-xs text-slate-500">{l.shipped_qty || 0}/{l.qty} shipped</span>
            <input type="number" min="0" max={left[i]} step="any" placeholder={String(left[i])} className={`${inputCls} w-24`} value={qty[i] ?? ""} onChange={(e) => setQty({ ...qty, [i]: e.target.value })} data-testid={`ship-qty-${i}`} /></div>
        ))}
        <div className="flex flex-wrap items-center gap-2 pt-2">
          <select className={`${inputCls} w-60`} value={wh} onChange={(e) => setWh(e.target.value)} data-testid="ship-warehouse"><option value="">Ship from…</option>{(whs.data?.items || []).map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}</select>
          <Button size="sm" className="bg-yellow-400 text-slate-900 hover:bg-yellow-300" disabled={!wh} onClick={ship} data-testid="ship-create">Pack shipment</Button>
          <span className="text-xs text-slate-500">Leave quantities blank to ship everything still pending.</span>
        </div>
      </div>
    </Panel>
  );
}
