import { ErrorNote, Loading, PageHeader } from "@/components/common/ui";
import { useFetch } from "@/lib/api";

function Node({ emp, kids }) {
  const reports = kids[emp.id] || [];
  return (
    <li className="space-y-3">
      <div data-testid={`org-node-${emp.number}`} className="inline-block min-w-[200px] rounded-lg border border-slate-200 border-l-4 border-l-yellow-400 bg-white px-4 py-3 shadow-sm">
        <p className="text-sm font-semibold text-slate-900">{emp.name}</p>
        <p className="text-xs text-slate-500">{emp.designation || "—"} · {emp.department_name || "—"}</p>
      </div>
      {reports.length > 0 && (
        <ul className="ml-6 space-y-3 border-l-2 border-dashed border-slate-200 pl-6">
          {reports.map((r) => <Node key={r.id} emp={r} kids={kids} />)}
        </ul>
      )}
    </li>
  );
}

export default function OrgChart() {
  const { data, error, loading } = useFetch("/hr/org-chart");
  if (error) return <ErrorNote text={error} />;
  if (loading && !data) return <Loading />;
  const ids = new Set(data.map((e) => e.id));
  const kids = {};
  data.forEach((e) => { if (e.manager_id && ids.has(e.manager_id)) (kids[e.manager_id] = kids[e.manager_id] || []).push(e); });
  const roots = data.filter((e) => !e.manager_id || !ids.has(e.manager_id));
  return (
    <>
      <PageHeader eyebrow="People & HR" title="Organisation chart" subtitle={`${data.length} active employees, built from reporting managers.`} />
      <div className="overflow-x-auto rounded-xl border border-slate-200 bg-slate-50 p-6 scroll-thin" data-testid="org-chart">
        <ul className="space-y-4">{roots.map((r) => <Node key={r.id} emp={r} kids={kids} />)}</ul>
      </div>
    </>
  );
}
