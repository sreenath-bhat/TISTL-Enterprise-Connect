import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { CreditCard } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import DataTable from "@/components/common/DataTable";
import { ErrorNote, Loading, PageHeader, Panel, Stat } from "@/components/common/ui";
import { errMsg, useApi, useFetch } from "@/lib/api";
import { fdate, inr } from "@/lib/format";

const istToday = () => new Date(Date.now() + 19800000).toISOString().slice(0, 10);
export const daysLeft = (exp) => (exp ? Math.round((Date.parse(exp) - Date.parse(istToday())) / 86400000) : null);

const loadCheckout = () => new Promise((res, rej) => {
  if (window.Razorpay) return res();
  const s = document.createElement("script");
  s.src = "https://checkout.razorpay.com/v1/checkout.js";
  s.onload = res;
  s.onerror = () => rej(new Error("Could not load Razorpay checkout"));
  document.body.appendChild(s);
});

const PAY_COLS = [{ key: "created_at", label: "Date", type: "date" }, { key: "plan_name", label: "Plan" }, { key: "cycle", type: "label" },
  { key: "amount", label: "Amount (incl. GST)", type: "inr" }, { key: "valid_until", label: "Valid until", type: "date" }, { key: "payment_id", label: "Payment ref", mono: true }, { key: "status", type: "status" }];

export default function Billing() {
  const { api, me, refreshMe } = useApi();
  const { data, error, loading, reload } = useFetch("/billing");
  const [busy, setBusy] = useState(null);
  const [provider, setProvider] = useState(null);
  const [params, setParams] = useSearchParams();
  useEffect(() => {
    const p = params.get("payment");
    if (!p) return;
    if (p === "success") { toast.success("Payment received — your plan has been renewed"); refreshMe(); }
    else toast.error(p === "failed" ? "Payment failed or was cancelled" : "Payment could not be verified");
    setParams({}, { replace: true });
  }, [params, setParams, refreshMe]);
  if (error) return <ErrorNote text={error} />;
  if (loading && !data) return <Loading />;
  const sub = data.subscription || {};
  const left = daysLeft(sub.expiry_date);
  const active = provider || data.providers?.[0];
  const payu = async (plan, cycle) => {
    const o = (await api.post("/billing/payu/order", { plan_id: plan.id, cycle })).data;
    const f = document.createElement("form");
    f.method = "POST";
    f.action = o.action;
    Object.entries(o.fields).forEach(([k, v]) => { const i = document.createElement("input"); i.type = "hidden"; i.name = k; i.value = v ?? ""; f.appendChild(i); });
    document.body.appendChild(f);
    f.submit();
  };
  const pay = async (plan, cycle) => {
    setBusy(`${plan.id}-${cycle}`);
    if (active === "payu") return payu(plan, cycle).catch((e) => { toast.error(errMsg(e)); setBusy(null); });
    try {
      await loadCheckout();
      const o = (await api.post("/billing/order", { plan_id: plan.id, cycle })).data;
      const rz = new window.Razorpay({
        key: o.key_id, amount: o.amount, currency: o.currency, order_id: o.order_id, name: "Enterprise Connect", description: o.description,
        prefill: { name: o.name, email: o.email }, theme: { color: "#FACC15" },
        handler: async (resp) => {
          try {
            const r = await api.post("/billing/verify", resp);
            toast.success(`Payment received — valid until ${fdate(r.data.valid_until)}`);
            reload(); refreshMe();
          } catch (e) { toast.error(errMsg(e)); }
        },
        modal: { ondismiss: () => setBusy(null) },
      });
      rz.on("payment.failed", (r) => toast.error(r.error?.description || "Payment failed"));
      rz.open();
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(null); }
  };
  return (
    <>
      <PageHeader eyebrow="Administration" title="Billing & plan" subtitle={`${me.organization?.name} · prices exclude ${data.gst_rate}% GST, added at checkout`} />
      {!data.configured && <ErrorNote text="Online payments are not switched on yet. The platform administrator needs to add Razorpay or PayU keys." />}
      {data.providers?.length > 1 && (
        <div className="flex items-center gap-2 text-sm" data-testid="provider-toggle">
          <span className="text-slate-500">Pay with</span>
          {data.providers.map((p) => (
            <button key={p} onClick={() => setProvider(p)} data-testid={`provider-${p}`}
              className={`rounded-full px-3 py-1 font-semibold ${active === p ? "bg-slate-900 text-white" : "border border-slate-200 bg-white text-slate-600"}`}>{p === "payu" ? "PayU" : "Razorpay"}</button>
          ))}
        </div>
      )}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Current plan" value={sub.plan_name || "—"} hint={sub.cycle} testid="billing-plan" />
        <Stat label="Valid until" value={fdate(sub.expiry_date)} testid="billing-expiry" />
        <Stat label="Days left" value={left === null ? "—" : Math.max(left, 0)} hint={left !== null && left < 0 ? "Expired — read-only" : left <= 7 ? "Renew soon" : "Active"} testid="billing-days-left" accent={left !== null && left <= 7} />
        <Stat label="Users allowed" value={sub.max_users || "—"} testid="billing-users" />
      </div>
      <div className="grid gap-4 md:grid-cols-3">
        {data.plans.map((p) => (
          <Panel key={p.id} testid={`billing-plan-${p.name}`} className={p.id === sub.plan_id ? "ring-2 ring-yellow-400" : ""}>
            <div className="space-y-3 p-5">
              <div className="flex items-center justify-between"><p className="text-lg font-bold">{p.name}</p>{p.id === sub.plan_id && <span className="rounded-full bg-yellow-100 px-2 py-0.5 text-xs font-semibold text-yellow-800">Current</span>}</div>
              <p className="text-sm text-slate-500">{p.description} · up to {p.max_users} users</p>
              <p className="font-num text-2xl font-bold">{inr(p.price_monthly)}<span className="text-xs font-normal text-slate-500"> / month</span></p>
              <div className="grid grid-cols-2 gap-2">
                <Button disabled={!data.configured || !!busy} onClick={() => pay(p, "monthly")} data-testid={`pay-${p.name}-monthly`}><CreditCard className="mr-1.5 h-4 w-4" />Monthly</Button>
                <Button variant="outline" disabled={!data.configured || !!busy} onClick={() => pay(p, "yearly")} data-testid={`pay-${p.name}-yearly`}>Yearly {inr(p.price_yearly)}</Button>
              </div>
            </div>
          </Panel>
        ))}
      </div>
      <Panel title="Payment history"><DataTable columns={PAY_COLS} rows={data.payments} testid="billing-payments-table" empty="No online payments yet" /></Panel>
    </>
  );
}
