import { useState } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";
import { DoorOpen, LogIn, LogOut, Search } from "lucide-react";
import { Button } from "@/components/ui/button";
import { PageHeader, Panel, StatusBadge } from "@/components/common/ui";
import { errMsg, useApi } from "@/lib/api";

export default function Gate() {
  const { api } = useApi();
  const [code, setCode] = useState("");
  const [v, setV] = useState(null);
  const find = async (e) => {
    e?.preventDefault();
    try { setV((await api.get(`/gate/pass/${code.trim().toUpperCase()}`)).data); } catch (err) { setV(null); toast.error(errMsg(err)); }
  };
  const act = async (name) => {
    try { await api.post(`/v1/visitors/${v.id}/actions/${name}`, { gate: "Main gate" }); toast.success(name === "check_in" ? "Checked in" : "Checked out"); find(); } catch (err) { toast.error(errMsg(err)); find(); }
  };
  const open = (v?.materials || []).filter((m) => m.returnable && m.status !== "closed");
  return (
    <>
      <PageHeader eyebrow="Facilities" title="Gate desk" subtitle="Type the visitor's 6-character pass code to check them in or out. Expired passes are refused automatically." />
      <form onSubmit={find} className="flex max-w-md gap-2">
        <input value={code} onChange={(e) => setCode(e.target.value)} maxLength={6} placeholder="Pass code" autoFocus
          className="h-12 flex-1 rounded-lg border border-slate-300 bg-white px-4 font-num text-xl uppercase tracking-[0.3em]" data-testid="gate-code-input" />
        <Button type="submit" className="h-12 bg-slate-900 px-5 text-yellow-400 hover:bg-slate-800" data-testid="gate-find-button"><Search className="h-5 w-5" /></Button>
      </form>
      {v && (
        <Panel title={<span className="flex items-center gap-2"><DoorOpen className="h-4 w-4" />{v.visitor_name}</span>} testid="gate-visitor" action={<StatusBadge value={v.status} testid="gate-status" />}>
          <div className="space-y-2 p-5 text-sm">
            <p>{v.company && <strong>{v.company} · </strong>}meeting <strong>{v.host_name}</strong> — {v.purpose}</p>
            <p className="text-slate-600">Valid {v.valid_from.replace("T", " ")} → {v.valid_until.replace("T", " ")} {!v.window_open && <span className="font-semibold text-red-600" data-testid="gate-window-closed">(outside the valid window)</span>}</p>
            {v.vehicle_no && <p className="text-slate-600">Vehicle: {v.vehicle_no}</p>}
            {open.length > 0 && <p className="rounded-md bg-red-50 p-2 text-red-800" data-testid="gate-materials">Returnable material outstanding: {open.map((m) => `${m.item_description} (${m.qty - (m.returned_qty || 0)} of ${m.qty})`).join(", ")}</p>}
            <div className="flex flex-wrap gap-2 pt-2">
              {v.status === "pass_issued" && <Button className="h-11 bg-yellow-400 text-slate-900 hover:bg-yellow-300" onClick={() => act("check_in")} data-testid="gate-checkin-button"><LogIn className="mr-1.5 h-4 w-4" />Check in</Button>}
              {v.status === "checked_in" && <Button className="h-11 bg-slate-900 text-yellow-400 hover:bg-slate-800" onClick={() => act("check_out")} data-testid="gate-checkout-button"><LogOut className="mr-1.5 h-4 w-4" />Check out</Button>}
              <Button variant="outline" className="h-11" asChild><Link to={`/app/visitors/${v.id}`} data-testid="gate-open-record">Open record</Link></Button>
            </div>
          </div>
        </Panel>
      )}
    </>
  );
}
