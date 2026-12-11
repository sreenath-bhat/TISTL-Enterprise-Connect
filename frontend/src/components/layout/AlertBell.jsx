import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Bell } from "lucide-react";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { useApi } from "@/lib/api";
import { fdatetime } from "@/lib/format";

export default function AlertBell() {
  const { api } = useApi();
  const [data, setData] = useState({ items: [], unread: 0 });
  const load = () => api.get("/alerts").then((r) => setData(r.data)).catch(() => {});
  useEffect(() => {
    load();
    const t = setInterval(load, 30000);
    window.addEventListener("alerts-changed", load);
    return () => { clearInterval(t); window.removeEventListener("alerts-changed", load); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const read = (id) => api.post(`/alerts/${id}/read`).then(load).catch(() => {});
  return (
    <Popover onOpenChange={(o) => o && load()}>
      <PopoverTrigger asChild>
        <button className="relative rounded-md p-1.5 text-slate-600 transition-colors hover:bg-yellow-50" data-testid="alert-bell">
          <Bell className="h-5 w-5" />
          {data.unread > 0 && <span className="absolute -right-0.5 -top-0.5 grid h-4 min-w-4 place-items-center rounded-full bg-red-600 px-1 text-[10px] font-bold text-white" data-testid="alert-bell-count">{data.unread}</span>}
        </button>
      </PopoverTrigger>
      <PopoverContent align="end" className="w-80 bg-white p-0" data-testid="alert-list">
        <div className="flex items-center justify-between border-b px-3 py-2 text-sm font-semibold">Alerts
          {data.unread > 0 && <button className="text-xs font-normal text-yellow-700" onClick={() => read("all")} data-testid="alert-read-all">Mark all read</button>}
        </div>
        {data.items.length ? data.items.map((a) => (
          <Link key={a.id} to={a.link || "#"} onClick={() => !a.read && read(a.id)} data-testid={`alert-${a.id}`}
            className={`block border-b border-slate-100 px-3 py-2 text-sm last:border-0 hover:bg-yellow-50 ${a.read ? "text-slate-500" : "font-medium text-slate-900"}`}>
            {a.title}<span className="block text-xs font-normal text-slate-500">{a.detail} · {fdatetime(a.at)}</span>
          </Link>
        )) : <p className="p-4 text-sm text-slate-500" data-testid="alert-empty">No alerts yet</p>}
      </PopoverContent>
    </Popover>
  );
}
