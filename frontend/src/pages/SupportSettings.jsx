import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { inputCls } from "@/components/common/FormDialog";
import { ErrorNote, Loading, PageHeader, Panel } from "@/components/common/ui";
import { errMsg, useApi, useFetch } from "@/lib/api";

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

export default function SupportSettings() {
  const { api, me } = useApi();
  const { data, error } = useFetch("/support/settings");
  const users = useFetch(me.user.role === "admin" ? "/users" : null);
  const [s, setS] = useState(null);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { if (data && !s) setS({ ...data, holidays: data.holidays.join(", "), sup: data.supervisors.General || data.supervisors["*"] || "" }); }, [data]);
  if (error) return <ErrorNote text={error} />;
  if (!s) return <Loading />;
  const admin = me.user.role === "admin";
  const save = async () => {
    try {
      await api.put("/support/settings", { ...s, supervisors: s.sup ? { "*": s.sup } : {} });
      toast.success("Support calendar saved");
    } catch (e) { toast.error(errMsg(e)); }
  };
  const up = (k) => (e) => setS({ ...s, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value });
  return (
    <>
      <PageHeader eyebrow="Service desk" title="Support calendar & SLA policy" subtitle="SLA clocks count only working hours, pause while waiting on the customer, and follow your reopen rule." />
      <Panel title="Working time" testid="support-settings">
        <div className="space-y-4 p-5 text-sm">
          <label className="flex items-center gap-2"><input type="checkbox" checked={s.business_hours} onChange={up("business_hours")} disabled={!admin} data-testid="ss-business-hours" />Count business hours only (off = 24 × 7)</label>
          <div className="flex flex-wrap gap-2">{DAYS.map((d, i) => (
            <label key={d} className="flex items-center gap-1"><input type="checkbox" disabled={!admin} checked={s.work_days.includes(i)} data-testid={`ss-day-${i}`}
              onChange={(e) => setS({ ...s, work_days: e.target.checked ? [...s.work_days, i] : s.work_days.filter((x) => x !== i) })} />{d}</label>))}</div>
          <div className="flex gap-3">
            <label>From <input className={inputCls} value={s.start} onChange={up("start")} disabled={!admin} data-testid="ss-start" /></label>
            <label>To <input className={inputCls} value={s.end} onChange={up("end")} disabled={!admin} data-testid="ss-end" /></label>
          </div>
          <label className="block">Holidays (YYYY-MM-DD, comma separated)<textarea rows={2} className={inputCls} value={s.holidays} onChange={up("holidays")} disabled={!admin} data-testid="ss-holidays" /></label>
          <div className="flex flex-wrap gap-3">
            <label>Reopen window (days) <input type="number" className={inputCls} value={s.reopen_window_days} onChange={up("reopen_window_days")} disabled={!admin} data-testid="ss-reopen-window" /></label>
            <label>On reopen <select className={inputCls} value={s.reopen_policy} onChange={up("reopen_policy")} disabled={!admin} data-testid="ss-reopen-policy">
              <option value="resume">Continue the remaining SLA</option><option value="restart">Start a fresh SLA</option></select></label>
            <label>Breach alerts go to <select className={inputCls} value={s.sup} onChange={up("sup")} disabled={!admin} data-testid="ss-supervisor">
              <option value="">Nobody</option>{(users.data?.users || []).filter((u) => u.status !== "revoked").map((u) => <option key={u.user_id} value={u.user_id}>{u.name} ({u.role})</option>)}</select></label>
          </div>
          {admin && <Button onClick={save} className="bg-yellow-400 text-slate-900 hover:bg-yellow-300" data-testid="ss-save">Save</Button>}
        </div>
      </Panel>
    </>
  );
}
