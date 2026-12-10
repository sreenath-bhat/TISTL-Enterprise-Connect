import { Link } from "react-router-dom";
import { ChevronRight, MapPin, Wrench } from "lucide-react";
import { ErrorNote, Loading, PageHeader, StatusBadge } from "@/components/common/ui";
import { useFetch } from "@/lib/api";
import { fdatetime } from "@/lib/format";

export default function MyVisits() {
  const { data, error } = useFetch("/field/my-visits");
  if (error) return <ErrorNote text={error} />;
  if (!data) return <Loading text="Loading your visits" />;
  return (
    <>
      <PageHeader eyebrow="Field service" title="My visits" subtitle="Today's and upcoming jobs assigned to you. Open a visit to check in, log parts and get the customer's signature." />
      {!data.items.length && <p className="rounded-lg border border-dashed border-slate-300 p-8 text-center text-sm text-slate-500" data-testid="my-visits-empty">No visits assigned to you right now.</p>}
      <div className="space-y-3" data-testid="my-visits-list">
        {data.items.map((v) => (
          <Link key={v.id} to={`/app/service_visits/${v.id}`} data-testid={`my-visit-${v.number}`}
            className="flex items-center gap-3 rounded-xl border border-slate-200 bg-white p-4 transition-colors hover:border-yellow-400 hover:bg-yellow-50/50">
            <span className="grid h-11 w-11 shrink-0 place-items-center rounded-lg bg-slate-900 text-yellow-400"><Wrench className="h-5 w-5" /></span>
            <div className="min-w-0 flex-1">
              <p className="text-xs font-semibold text-slate-500">{v.number} · {fdatetime(v.scheduled_at)}{v.priority ? ` · ${v.priority}` : ""}</p>
              <p className="truncate text-base font-semibold text-slate-900">{v.account_name}</p>
              <p className="truncate text-sm text-slate-600">{v.equipment ? `${v.equipment} — ` : ""}{v.problem}</p>
              {v.site_address && <p className="mt-0.5 flex items-center gap-1 truncate text-xs text-slate-500"><MapPin className="h-3 w-3" />{v.site_address}</p>}
            </div>
            <div className="flex flex-col items-end gap-1"><StatusBadge value={v.status} testid={`my-visit-status-${v.number}`} /><ChevronRight className="h-5 w-5 text-slate-400" /></div>
          </Link>
        ))}
      </div>
    </>
  );
}
