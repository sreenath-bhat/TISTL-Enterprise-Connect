import { Link } from "react-router-dom";
import { Bar, BarChart, CartesianGrid, Cell, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { ArrowUpRight } from "lucide-react";
import { ErrorNote, Loading, PageHeader, Panel, Stat } from "@/components/common/ui";
import { useApi, useFetch } from "@/lib/api";
import { compactInr, fdatetime, inr, label } from "@/lib/format";

const COLORS = ["#0F172A", "#FACC15", "#334155", "#CA8A04", "#64748B"];

function Quick({ to, children, testid }) {
  return (
    <Link to={to} data-testid={testid} className="group flex items-center justify-between rounded-lg border border-slate-200 bg-white px-4 py-3 text-sm font-medium text-slate-700 transition-colors hover:border-yellow-400 hover:text-slate-900">
      {children}<ArrowUpRight className="h-4 w-4 text-slate-400 transition-transform group-hover:-translate-y-0.5 group-hover:translate-x-0.5 group-hover:text-yellow-600" />
    </Link>
  );
}

export default function Dashboard() {
  const { me } = useApi();
  const { data: d, error, loading } = useFetch("/dashboard");
  if (error) return <ErrorNote text={error} />;
  if (loading && !d) return <Loading />;
  const hour = new Date().getHours();
  const greet = hour < 12 ? "Good morning" : hour < 17 ? "Good afternoon" : "Good evening";
  const stats = [
    d.weighted_pipeline !== undefined && { l: "Weighted pipeline", v: compactInr(d.weighted_pipeline), h: `Open ${compactInr(d.pipeline_value)}`, t: "kpi-weighted-pipeline" },
    d.revenue !== undefined && { l: "Posted revenue", v: compactInr(d.revenue), h: `Expenses ${compactInr(d.expenses)}`, t: "kpi-revenue", accent: true },
    d.receivables !== undefined && { l: "Receivables", v: compactInr(d.receivables), h: `Bank ${compactInr(d.bank_balance)}`, t: "kpi-receivables" },
    d.gst_payable !== undefined && { l: "Net GST payable", v: compactInr(d.gst_payable), h: "Output − input credit", t: "kpi-gst" },
    d.stock_value !== undefined && { l: "Stock value", v: compactInr(d.stock_value), h: `${d.low_stock} SKUs at reorder`, t: "kpi-stock" },
    d.open_tickets !== undefined && { l: "Open tickets", v: d.open_tickets, h: `${d.breached_tickets} breached SLA`, t: "kpi-tickets" },
    d.lead_conversion !== undefined && { l: "Lead conversion", v: d.lead_conversion === null ? "N/A" : `${d.lead_conversion}%`, h: `${d.open_leads} open leads`, t: "kpi-lead-conversion" },
    d.active_projects !== undefined && { l: "Active projects", v: d.active_projects, h: `${d.pending_timesheets} timesheets to approve`, t: "kpi-projects" },
    d.headcount !== undefined && { l: "Headcount", v: d.headcount, h: `${d.present_today} present today · ${d.pending_leaves} leave requests`, t: "kpi-headcount" },
    { l: "Pending approvals", v: d.pending_approvals, h: "Waiting on you", t: "kpi-approvals" },
  ].filter(Boolean);
  return (
    <>
      <PageHeader eyebrow={me.organization?.name} title={`${greet}, ${me.user.name.split(" ")[0]}`} subtitle="Here's how the business is moving today." />
      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-4">
        {stats.map((s, i) => <div key={s.t} style={{ animationDelay: `${i * 40}ms` }} className="fade-up min-w-0"><Stat label={s.l} value={s.v} hint={s.h} testid={s.t} accent={s.accent} /></div>)}
      </div>
      <div className="grid gap-6 lg:grid-cols-3">
        {d.revenue_by_month && (
          <Panel title="Revenue by month (posted, excl. GST)" className="lg:col-span-2" testid="chart-revenue">
            <div className="h-64 p-3">
              <ResponsiveContainer>
                <BarChart data={d.revenue_by_month}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" vertical={false} />
                  <XAxis dataKey="month" tick={{ fontSize: 11 }} />
                  <YAxis tickFormatter={compactInr} tick={{ fontSize: 11 }} width={70} />
                  <Tooltip formatter={(v) => inr(v)} />
                  <Bar dataKey="revenue" fill="#EAB308" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </Panel>
        )}
        {d.deals_by_stage && (
          <Panel title="Pipeline by stage" testid="chart-pipeline" className={d.revenue_by_month ? "" : "lg:col-span-2"}>
            <div className="h-64 p-3">
              <ResponsiveContainer>
                <PieChart>
                  <Pie data={d.deals_by_stage.filter((s) => s.value)} dataKey="value" nameKey="stage" innerRadius={55} outerRadius={90} paddingAngle={2}>
                    {d.deals_by_stage.map((_, i) => <Cell key={i} fill={COLORS[i % COLORS.length]} />)}
                  </Pie>
                  <Tooltip formatter={(v, n) => [inr(v), label(n)]} />
                </PieChart>
              </ResponsiveContainer>
            </div>
          </Panel>
        )}
        {d.aging && (
          <Panel title="Receivables aging" testid="aging-panel">
            <ul className="divide-y divide-slate-100">
              {["Current", "1-30", "31-60", "61-90", "90+"].map((b) => (
                <li key={b} className="flex justify-between px-5 py-2.5 text-sm"><span className="text-slate-600">{b} days</span><span className="font-num font-semibold">{inr(d.aging[b] || 0)}</span></li>
              ))}
            </ul>
          </Panel>
        )}
        <Panel title="Quick actions" testid="quick-actions">
          <div className="grid gap-2 p-4">
            {me.permissions.leads?.write && <Quick to="/app/leads" testid="quick-leads">Capture a lead</Quick>}
            {me.permissions.quotes?.write && <Quick to="/app/quotes/new" testid="quick-quote">Create a GST quotation</Quick>}
            {me.permissions.invoices?.write && <Quick to="/app/invoices/new" testid="quick-invoice">Raise an invoice</Quick>}
            {me.permissions.timesheets?.write && <Quick to="/app/timesheets" testid="quick-timesheet">Log time</Quick>}
            {me.permissions.tickets?.write && <Quick to="/app/tickets" testid="quick-ticket">Raise a support ticket</Quick>}
            <Quick to="/app/reports" testid="quick-reports">Open report catalogue</Quick>
          </div>
        </Panel>
        <Panel title="Recent activity" testid="recent-activity" className={d.aging ? "" : "lg:col-span-2"}>
          <ul className="divide-y divide-slate-100">
            {d.recent_activity.length === 0 && <li className="p-5 text-sm text-slate-500">No activity yet.</li>}
            {d.recent_activity.map((a, i) => (
              <li key={i} className="flex justify-between gap-3 px-5 py-2.5 text-sm">
                <span className="truncate"><span className="font-medium text-slate-800">{a.actor}</span> <span className="text-slate-500">{label(a.action)} {label(a.entity)}</span> <span className="font-num text-xs text-slate-400">{a.detail}</span></span>
                <span className="whitespace-nowrap text-xs text-slate-400">{fdatetime(a.at)}</span>
              </li>
            ))}
          </ul>
        </Panel>
      </div>
    </>
  );
}
