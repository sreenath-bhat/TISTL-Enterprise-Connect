import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { MapContainer, Marker, Polyline, Popup, TileLayer, useMap } from "react-leaflet";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { Car, Clock, Route } from "lucide-react";
import { ErrorNote, Loading, PageHeader, Panel, Stat, StatusBadge } from "@/components/common/ui";
import { useApi, useFetch } from "@/lib/api";

const pin = (label, dark) => L.divIcon({ className: "", iconSize: [30, 30], iconAnchor: [15, 15],
  html: `<div style="width:30px;height:30px;border-radius:9999px;display:grid;place-items:center;font:700 13px 'IBM Plex Sans',sans-serif;border:2px solid #fff;box-shadow:0 2px 6px rgba(0,0,0,.35);background:${dark ? "#0B1220" : "#FACC15"};color:${dark ? "#FACC15" : "#0B1220"}">${label}</div>` });

function Fit({ pts }) {
  const map = useMap();
  const key = JSON.stringify(pts);
  useEffect(() => { if (pts.length) map.fitBounds(pts, { padding: [40, 40], maxZoom: 14 }); }, [key]); // eslint-disable-line react-hooks/exhaustive-deps
  return null;
}

export default function RouteMap() {
  const { me } = useApi();
  const [day, setDay] = useState(new Date().toLocaleDateString("en-CA"));
  const [tech, setTech] = useState("");
  const [order, setOrder] = useState("scheduled");
  const { data, error } = useFetch(`/field/day-route?date=${day}&order=${order}${tech ? `&technician_id=${tech}` : ""}`, [day, tech, order]);
  const dispatcher = ["admin", "support", "operations"].includes(me.user.role);
  const pts = data ? [...(data.depot ? [[data.depot.lat, data.depot.lng]] : []), ...data.stops.map((s) => [s.lat, s.lng])] : [];
  return (
    <>
      <PageHeader eyebrow="Field service" title="Technician day map" subtitle="Visits for the day in driving order with travel times. Drive times are road estimates from OpenStreetMap without live traffic.">
        <input type="date" value={day} onChange={(e) => e.target.value && setDay(e.target.value)} className="h-9 rounded-md border border-slate-200 bg-white px-2 text-sm" data-testid="route-date-input" />
        {dispatcher && (
          <select value={tech} onChange={(e) => setTech(e.target.value)} className="h-9 rounded-md border border-slate-200 bg-white px-2 text-sm" data-testid="route-tech-select">
            <option value="">Me</option>
            {(data?.technicians || []).map((t) => <option key={t.user_id} value={t.user_id}>{t.name}</option>)}
          </select>
        )}
        <select value={order} onChange={(e) => setOrder(e.target.value)} className="h-9 rounded-md border border-slate-200 bg-white px-2 text-sm" data-testid="route-order-select">
          <option value="scheduled">Booked time order (keeps appointments)</option><option value="best">Shortest drive (ignores booked times)</option>
        </select>
      </PageHeader>
      {error && <ErrorNote text={error} />}
      {!data && !error && <Loading text="Planning the route (looking up addresses can take a few seconds)" />}
      {data && (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Stat label="Stops" value={data.stops.length} testid="route-stops" accent />
            <Stat label="Driving" value={`${data.total_km} km`} hint={`${data.drive_minutes} min`} testid="route-km" />
            <Stat label="Day ends about" value={data.finish || "—"} hint={`${data.onsite_minutes} min per visit`} testid="route-finish" />
            <Stat label="Times" value={data.source === "road" ? "Road route" : "Straight-line estimate"} testid="route-source" />
          </div>
          <div className="grid gap-5 lg:grid-cols-[1.4fr_1fr]">
            <div className="h-[420px] overflow-hidden rounded-xl border border-slate-200 lg:h-[560px]" data-testid="route-map">
              <MapContainer center={pts[0] || [12.97, 77.59]} zoom={12} className="h-full w-full" scrollWheelZoom>
                <TileLayer attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>' url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" />
                {data.depot && <Marker position={[data.depot.lat, data.depot.lng]} icon={pin("HQ", true)}><Popup>Start: {data.depot_label}</Popup></Marker>}
                {data.stops.map((s) => <Marker key={s.id} position={[s.lat, s.lng]} icon={pin(s.seq)}><Popup><b>{s.seq}. {s.account_name}</b><br />{s.number} · ETA {s.eta}<br />{s.site_address}</Popup></Marker>)}
                {data.line.length > 1 && <Polyline positions={data.line} pathOptions={{ color: "#0B1220", weight: 4, opacity: 0.75 }} />}
                <Fit pts={pts} />
              </MapContainer>
            </div>
            <Panel title="Route" testid="route-list">
              {!data.stops.length && <p className="p-5 text-sm text-slate-500" data-testid="route-empty">No visits with an address on this day.</p>}
              <ol>
                {data.stops.map((s) => (
                  <li key={s.id} className="border-b border-slate-100 last:border-0" data-testid={`route-stop-${s.seq}`}>
                    {s.leg_minutes > 0 && <p className="flex items-center gap-1.5 bg-slate-50 px-4 py-1 text-xs text-slate-500"><Car className="h-3.5 w-3.5" />{s.leg_minutes} min · {s.leg_km} km</p>}
                    <Link to={`/app/service_visits/${s.id}`} className="flex gap-3 px-4 py-3 hover:bg-yellow-50/60">
                      <span className="grid h-7 w-7 shrink-0 place-items-center rounded-full bg-yellow-400 text-xs font-bold text-slate-900">{s.seq}</span>
                      <div className="min-w-0 flex-1">
                        <p className="truncate font-semibold text-slate-900">{s.account_name}</p>
                        <p className="truncate text-xs text-slate-500">{s.site_address}</p>
                        <p className="mt-0.5 flex items-center gap-2 text-xs"><Clock className="h-3.5 w-3.5 text-slate-400" />Arrive ~{s.eta} · booked {s.scheduled_at.slice(11, 16)}
                          {s.late_minutes > 10 && <span className="font-semibold text-red-600" data-testid={`route-late-${s.seq}`}>{s.late_minutes} min late</span>}</p>
                      </div>
                      <StatusBadge value={s.status} />
                    </Link>
                  </li>
                ))}
              </ol>
              {data.unplaced.length > 0 && <p className="border-t border-slate-100 p-4 text-xs text-red-700" data-testid="route-unplaced"><Route className="mr-1 inline h-3.5 w-3.5" />Couldn't find on the map: {data.unplaced.map((u) => u.number).join(", ")} — add the site latitude/longitude or a fuller address.</p>}
            </Panel>
          </div>
        </>
      )}
    </>
  );
}
