import { useState } from "react";
import { Building2, Pencil, Plus } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import FormDialog from "@/components/common/FormDialog";
import { ErrorNote, Loading, PageHeader, Panel, Stat, StatusBadge } from "@/components/common/ui";
import { STATES } from "@/config/resources";
import { errMsg, useApi, useFetch } from "@/lib/api";
import { fdate, inr, label } from "@/lib/format";

const MODULES = ["crm", "finance", "inventory", "projects", "support", "hr", "facilities"];
const today = () => new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });

function PlanForm({ open, setOpen, plan, onSaved }) {
  const { api } = useApi();
  const fields = [{ key: "name", required: true, label: "Plan name" }, { key: "description" },
    { key: "price_monthly", type: "number", required: true, label: "Monthly price (₹)" }, { key: "price_yearly", type: "number", required: true, label: "Yearly price (₹)" },
    { key: "max_users", type: "number", required: true, label: "Maximum users" },
    ...MODULES.map((m) => ({ key: `m_${m}`, type: "checkbox", label: `Includes ${label(m === "crm" ? "CRM & Sales" : m === "hr" ? "HR & Payroll" : m === "facilities" ? "Facilities, Visitors & Fleet" : m)}` }))];
  const initial = plan ? { ...plan, ...Object.fromEntries(MODULES.map((m) => [`m_${m}`, plan.modules.includes(m)])) } : { m_crm: true, m_finance: true };
  return (
    <FormDialog open={open} onOpenChange={setOpen} title={plan ? `Edit ${plan.name}` : "New plan"} fields={fields} initial={initial} testid="plan"
      onSubmit={async (f) => {
        const body = { name: f.name, description: f.description || "", price_monthly: Number(f.price_monthly), price_yearly: Number(f.price_yearly),
          max_users: Number(f.max_users), modules: MODULES.filter((m) => f[`m_${m}`]), active: true };
        if (plan) await api.put(`/platform/plans/${plan.id}`, body); else await api.post("/platform/plans", body);
        toast.success("Plan saved");
        onSaved();
      }} />
  );
}

export default function Platform() {
  const { api, me } = useApi();
  const tenants = useFetch("/platform/tenants");
  const plans = useFetch("/platform/plans");
  const [onboard, setOnboard] = useState(false);
  const [planDlg, setPlanDlg] = useState(null);
  const [subFor, setSubFor] = useState(null);
  if (!me.user.is_super) return <ErrorNote text="Platform super admin only." />;
  if (tenants.error || plans.error) return <ErrorNote text={tenants.error || plans.error} />;
  if (!tenants.data || !plans.data) return <Loading />;
  const planOpts = plans.data.map((p) => p.id);
  const planName = Object.fromEntries(plans.data.map((p) => [p.id, `${p.name} · ${p.max_users} users`]));
  const planField = { key: "plan_id", type: "select", options: planOpts, required: true, label: "Plan", display: planName };
  const status = async (t, s) => {
    try { await api.put(`/platform/tenants/${t.tenant_id}/status`, { status: s }); toast.success(`Tenant ${s}`); tenants.reload(); } catch (e) { toast.error(errMsg(e)); }
  };
  const expired = (t) => t.subscription?.expiry_date && t.subscription.expiry_date < today();
  return (
    <>
      <PageHeader eyebrow="Platform administration" title="Tenants & subscriptions" subtitle="Onboard businesses, assign plans and control user limits, modules and expiry.">
        <Button onClick={() => setOnboard(true)} data-testid="onboard-tenant-button"><Building2 className="mr-1.5 h-4 w-4" />Onboard business</Button>
      </PageHeader>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Tenants" value={tenants.data.length} testid="platform-tenants" />
        <Stat label="Active" value={tenants.data.filter((t) => t.status === "active" && !expired(t)).length} testid="platform-active" />
        <Stat label="Expired" value={tenants.data.filter(expired).length} testid="platform-expired" />
        <Stat label="Monthly recurring" accent testid="platform-mrr" value={inr(tenants.data.filter((t) => t.status === "active" && !expired(t)).reduce((a, t) => a + (t.subscription ? (t.subscription.cycle === "yearly" ? t.subscription.price / 12 : t.subscription.price) : 0), 0))} />
      </div>
      <Panel title="Plans" action={<Button size="sm" variant="outline" onClick={() => setPlanDlg("new")} data-testid="new-plan-button"><Plus className="mr-1 h-4 w-4" />Plan</Button>}>
        <div className="grid gap-3 p-4 md:grid-cols-3">
          {plans.data.map((p) => (
            <div key={p.id} data-testid={`plan-card-${p.name}`} className="rounded-lg border border-slate-200 p-4">
              <div className="flex items-start justify-between">
                <div><p className="font-bold text-slate-900">{p.name}</p><p className="text-xs text-slate-500">{p.description}</p></div>
                <button onClick={() => setPlanDlg(p)} data-testid={`edit-plan-${p.name}`} className="text-slate-400 hover:text-slate-900"><Pencil className="h-4 w-4" /></button>
              </div>
              <p className="mt-3 font-num text-xl font-bold">{inr(p.price_monthly)}<span className="text-xs font-normal text-slate-500"> / month</span></p>
              <p className="font-num text-xs text-slate-500">{inr(p.price_yearly)} / year · up to {p.max_users} users</p>
              <div className="mt-3 flex flex-wrap gap-1">{p.modules.map((m) => <span key={m} className="rounded-full bg-yellow-100 px-2 py-0.5 text-[11px] font-medium text-yellow-800">{m.toUpperCase()}</span>)}</div>
            </div>
          ))}
        </div>
      </Panel>
      <Panel title="Tenants">
        <div className="overflow-x-auto scroll-thin">
          <table className="w-full min-w-[900px] text-sm" data-testid="tenants-table">
            <thead><tr className="bg-slate-50 text-left text-xs font-semibold uppercase tracking-wider text-slate-500">
              <th className="px-4 py-2.5">Business</th><th className="px-4">Plan</th><th className="px-4">Users</th><th className="px-4">Valid</th><th className="px-4">Status</th><th /></tr></thead>
            <tbody>
              {tenants.data.map((t) => (
                <tr key={t.tenant_id} className="border-b border-slate-100" data-testid={`tenant-row-${t.tenant_id}`}>
                  <td className="px-4 py-3"><p className="font-medium text-slate-900">{t.name}</p><p className="font-num text-xs text-slate-500">{t.gstin || "No GSTIN"} · {t.state}</p></td>
                  <td className="px-4">{t.subscription ? <><p>{t.subscription.plan_name} · {label(t.subscription.cycle)}</p><p className="font-num text-xs text-slate-500">{inr(t.subscription.price)}</p></> : "—"}</td>
                  <td className="px-4 font-num">{t.seats_used} / {t.subscription?.max_users ?? "∞"}{t.pending_invites ? <span className="text-xs text-slate-500"> (+{t.pending_invites} invited)</span> : null}</td>
                  <td className="px-4 text-xs">{fdate(t.subscription?.start_date)} → <span className={expired(t) ? "font-semibold text-red-600" : ""}>{fdate(t.subscription?.expiry_date)}</span></td>
                  <td className="px-4"><StatusBadge value={t.status === "suspended" ? "suspended" : expired(t) ? "expired" : t.status} /></td>
                  <td className="space-x-2 whitespace-nowrap px-4 text-right">
                    <Button size="sm" variant="outline" onClick={() => setSubFor(t)} data-testid={`tenant-plan-${t.tenant_id}`}>Renew / change plan</Button>
                    {t.tenant_id !== me.user.tenant_id && (t.status === "suspended"
                      ? <Button size="sm" variant="outline" onClick={() => status(t, "active")} data-testid={`tenant-activate-${t.tenant_id}`}>Activate</Button>
                      : <Button size="sm" variant="outline" className="text-red-700" onClick={() => status(t, "suspended")} data-testid={`tenant-suspend-${t.tenant_id}`}>Suspend</Button>)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>
      <FormDialog open={onboard} onOpenChange={setOnboard} title="Onboard a business" testid="onboard" initial={{ cycle: "monthly", start_date: today(), state: "Karnataka" }}
        fields={[{ key: "name", required: true, label: "Business name" }, { key: "legal_name" }, { key: "gstin", label: "GSTIN" },
          { key: "state", type: "select", options: STATES }, { key: "city" }, { key: "admin_name", label: "Admin's name" },
          { key: "admin_email", type: "email", required: true, label: "Admin's email (they sign up with this)" }, planField,
          { key: "cycle", type: "select", options: ["monthly", "yearly"], required: true, label: "Billing cycle" }, { key: "start_date", type: "date", required: true, label: "Start (execution) date" }]}
        onSubmit={async (f) => { await api.post("/platform/tenants", f); toast.success(`${f.name} onboarded — ${f.admin_email} can now sign up`); tenants.reload(); }} />
      <FormDialog open={!!subFor} onOpenChange={(o) => !o && setSubFor(null)} title={`Subscription · ${subFor?.name}`} testid="subscription"
        initial={subFor ? { plan_id: subFor.subscription?.plan_id, cycle: subFor.subscription?.cycle || "monthly", start_date: today() } : {}}
        fields={[planField, { key: "cycle", type: "select", options: ["monthly", "yearly"], required: true, label: "Billing cycle" }, { key: "start_date", type: "date", required: true, label: "Start date" }]}
        onSubmit={async (f) => { const r = await api.put(`/platform/tenants/${subFor.tenant_id}/subscription`, f); toast.success(`Valid until ${fdate(r.data.expiry_date)}`); tenants.reload(); }} />
      {planDlg && <PlanForm open={!!planDlg} setOpen={(o) => !o && setPlanDlg(null)} plan={planDlg === "new" ? null : planDlg} onSaved={plans.reload} />}
    </>
  );
}
