import { useEffect, useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { Plus, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { inputCls, RefSelect } from "@/components/common/FormDialog";
import { ErrorNote, Loading, PageHeader, Panel } from "@/components/common/ui";
import { GST_RATES, RESOURCES, STATES } from "@/config/resources";
import { errMsg, useApi } from "@/lib/api";
import { inr } from "@/lib/format";

const SHIP = ["invoices", "sales_orders"];
const PARTY = { quotes: "accounts", sales_orders: "accounts", invoices: "accounts", purchase_orders: "vendors", bills: "vendors" };
const blank = { item_id: "", description: "", hsn: "", qty: 1, rate: 0, discount_pct: 0, gst_rate: 18 };

export function calc(lines, intra) {
  let sub = 0, tax = 0;
  const out = lines.map((l) => {
    const taxable = Math.round(Number(l.qty || 0) * Number(l.rate || 0) * (1 - Number(l.discount_pct || 0) / 100) * 100) / 100;
    const t = Math.round(taxable * Number(l.gst_rate || 0)) / 100;
    sub += taxable; tax += t;
    return { taxable, tax: t };
  });
  return { out, sub, tax, cgst: intra ? tax / 2 : 0, sgst: intra ? tax / 2 : 0, igst: intra ? 0 : tax, total: sub + tax };
}

function LineRow({ l, i, items, set, remove, computed }) {
  const pick = (id) => {
    const it = items.find((x) => x.id === id);
    set(i, it ? { item_id: id, sku: it.sku, description: it.name, hsn: it.hsn, rate: it.price, gst_rate: it.gst_rate } : { item_id: "" });
  };
  const cell = "rounded border border-slate-200 px-2 py-1.5 text-sm outline-none focus:border-yellow-500 w-full";
  return (
    <tr className="border-b border-slate-100 align-top">
      <td className="p-2 min-w-[220px]">
        <select data-testid={`line-${i}-item`} className={cell} value={l.item_id || ""} onChange={(e) => pick(e.target.value)}>
          <option value="">Custom line…</option>
          {items.map((it) => <option key={it.id} value={it.id}>{it.sku} · {it.name}</option>)}
        </select>
        <input data-testid={`line-${i}-description`} className={`${cell} mt-1`} placeholder="Description" value={l.description || ""} onChange={(e) => set(i, { description: e.target.value })} />
      </td>
      <td className="p-2 w-24"><input data-testid={`line-${i}-hsn`} className={`${cell} font-num`} value={l.hsn || ""} onChange={(e) => set(i, { hsn: e.target.value })} /></td>
      <td className="p-2 w-20"><input data-testid={`line-${i}-qty`} type="number" step="any" min="0" className={`${cell} text-right font-num`} value={l.qty} onChange={(e) => set(i, { qty: e.target.value })} /></td>
      <td className="p-2 w-28"><input data-testid={`line-${i}-rate`} type="number" step="any" min="0" className={`${cell} text-right font-num`} value={l.rate} onChange={(e) => set(i, { rate: e.target.value })} /></td>
      <td className="p-2 w-20"><input data-testid={`line-${i}-discount`} type="number" step="any" min="0" max="100" className={`${cell} text-right font-num`} value={l.discount_pct} onChange={(e) => set(i, { discount_pct: e.target.value })} /></td>
      <td className="p-2 w-20">
        <select data-testid={`line-${i}-gst`} className={cell} value={l.gst_rate} onChange={(e) => set(i, { gst_rate: Number(e.target.value) })}>
          {GST_RATES.map((g) => <option key={g} value={g}>{g}%</option>)}
        </select>
      </td>
      <td className="p-2 w-32 text-right font-num text-sm pt-3">{inr(computed.taxable + computed.tax)}</td>
      <td className="p-2 w-10"><button type="button" data-testid={`line-${i}-remove`} onClick={() => remove(i)} className="p-1.5 text-slate-400 hover:text-red-600"><Trash2 className="h-4 w-4" /></button></td>
    </tr>
  );
}

export default function DocEditor() {
  const { entity, id } = useParams();
  const cfg = RESOURCES[entity];
  const nav = useNavigate();
  const { api, me } = useApi();
  const orgState = me.organization?.state || "Karnataka";
  const [doc, setDoc] = useState(null);
  const [items, setItems] = useState([]);
  const [busy, setBusy] = useState(false);
  const party = PARTY[entity];
  const partyKey = party === "accounts" ? "account_id" : "vendor_id";

  useEffect(() => {
    api.get("/v1/items?limit=500&sort=sku").then((r) => setItems(r.data.items)).catch(() => {});
    if (id) api.get(`/v1/${entity}/${id}`).then((r) => setDoc((d) => d || { ...r.data, ship_to_same: !(r.data.ship_to_name || r.data.ship_to_address) })).catch((e) => toast.error(errMsg(e)));
    else setDoc((d) => d || { place_of_supply: orgState, date: new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" }), lines: [{ ...blank }], ship_to_same: true });
  }, [entity, id]); // eslint-disable-line react-hooks/exhaustive-deps

  const intra = (doc?.place_of_supply || orgState) === orgState;
  const totals = useMemo(() => calc(doc?.lines || [], intra), [doc, intra]);
  if (!cfg?.doc) return <ErrorNote text="Unknown document" />;
  if (!doc) return <Loading />;
  const setLine = (i, patch) => setDoc((d) => ({ ...d, lines: d.lines.map((l, j) => (j === i ? { ...l, ...patch } : l)) }));
  const save = async (e) => {
    e.preventDefault();
    setBusy(true);
    const body = { [partyKey]: doc[partyKey], place_of_supply: doc.place_of_supply, date: doc.date, due_date: doc.due_date, valid_until: doc.valid_until,
      warehouse_id: doc.warehouse_id, notes: doc.notes, vendor_ref: doc.vendor_ref,
      ...(SHIP.includes(entity) ? Object.fromEntries(["customer_po_number", "customer_po_date", "ship_to_name", "ship_to_address", "ship_to_gstin", "ship_to_state"]
        .map((k) => [k, doc.ship_to_same && k.startsWith("ship_to") ? "" : doc[k] || ""])) : {}),
      lines: doc.lines.map((l) => ({ ...l, qty: Number(l.qty), rate: Number(l.rate), discount_pct: Number(l.discount_pct || 0), gst_rate: Number(l.gst_rate) })) };
    try {
      const r = id ? await api.patch(`/v1/${entity}/${id}`, { ...body, version: doc.version }) : await api.post(`/v1/${entity}`, body);
      toast.success(`${cfg.singular} saved`);
      nav(`/app/${entity}/${r.data.id}`);
    } catch (err) {
      toast.error(errMsg(err));
    } finally {
      setBusy(false);
    }
  };
  const f = (k) => ({ value: doc[k] || "", onChange: (e) => setDoc({ ...doc, [k]: e.target.value }) });
  return (
    <form onSubmit={save} className="space-y-6">
      <PageHeader eyebrow={id ? doc.number : "New document"} title={`${id ? "Edit" : "New"} ${cfg.singular.toLowerCase()}`}>
        <Button type="button" variant="outline" onClick={() => nav(-1)} data-testid="doc-cancel-button">Cancel</Button>
        <Button type="submit" disabled={busy} className="bg-yellow-400 text-slate-900 hover:bg-yellow-300" data-testid="doc-save-button">{busy ? "Saving…" : "Save draft"}</Button>
      </PageHeader>
      {SHIP.includes(entity) && (
        <Panel title="Customer PO & ship-to">
          <div className="grid gap-4 p-4 sm:grid-cols-2 lg:grid-cols-4 sm:p-5">
            <label className="space-y-1.5"><span className="text-xs font-medium text-slate-600">Customer PO no.</span><input data-testid="doc-po-number" className={inputCls} {...f("customer_po_number")} /></label>
            <label className="space-y-1.5"><span className="text-xs font-medium text-slate-600">PO date</span><input data-testid="doc-po-date" type="date" className={inputCls} {...f("customer_po_date")} /></label>
            <label className="flex items-center gap-2 self-end pb-2 text-sm font-medium text-slate-700 lg:col-span-2">
              <input type="checkbox" className="h-4 w-4 accent-yellow-600" checked={!!doc.ship_to_same} onChange={(e) => setDoc({ ...doc, ship_to_same: e.target.checked })} data-testid="doc-ship-same" />
              Ship To: Same as Bill To</label>
            {!doc.ship_to_same && <>
              <label className="space-y-1.5"><span className="text-xs font-medium text-slate-600">Ship-to name *</span><input data-testid="doc-ship-name" required className={inputCls} {...f("ship_to_name")} /></label>
              <label className="space-y-1.5"><span className="text-xs font-medium text-slate-600">Ship-to GSTIN</span><input data-testid="doc-ship-gstin" className={inputCls} {...f("ship_to_gstin")} /></label>
              <label className="space-y-1.5 lg:col-span-2"><span className="text-xs font-medium text-slate-600">Ship-to address *</span><input data-testid="doc-ship-address" required className={inputCls} {...f("ship_to_address")} /></label>
              <label className="space-y-1.5 lg:col-span-2"><span className="text-xs font-medium text-slate-600">Ship-to state</span>
                <select data-testid="doc-ship-state" className={inputCls} {...f("ship_to_state")}><option value="">—</option>{STATES.map((s) => <option key={s}>{s}</option>)}</select></label>
            </>}
          </div>
        </Panel>
      )}
      <Panel title="Header">
        <div className="grid gap-4 p-4 sm:grid-cols-2 lg:grid-cols-4 sm:p-5">
          <label className="space-y-1.5 lg:col-span-2"><span className="text-xs font-medium text-slate-600">{party === "accounts" ? "Customer" : "Vendor"} *</span>
            <RefSelect testid="doc-party-select" entity={party} required value={doc[partyKey]} onChange={(v) => {
              setDoc((d) => ({ ...d, [partyKey]: v }));
              if (v && party === "accounts") api.get(`/v1/accounts/${v}`).then((r) => STATES.includes(r.data.state) && setDoc((d) => ({ ...d, place_of_supply: r.data.state }))).catch(() => {});
            }} /></label>
          <label className="space-y-1.5"><span className="text-xs font-medium text-slate-600">Place of supply</span>
            <select data-testid="doc-place-of-supply" className={inputCls} {...f("place_of_supply")}>{STATES.map((s) => <option key={s}>{s}</option>)}</select></label>
          <label className="space-y-1.5"><span className="text-xs font-medium text-slate-600">Date</span><input data-testid="doc-date" type="date" className={inputCls} {...f("date")} /></label>
          {entity === "quotes" ? (
            <label className="space-y-1.5"><span className="text-xs font-medium text-slate-600">Valid until</span><input data-testid="doc-valid-until" type="date" className={inputCls} {...f("valid_until")} /></label>
          ) : ["invoices", "bills"].includes(entity) && (
            <label className="space-y-1.5"><span className="text-xs font-medium text-slate-600">Due date</span><input data-testid="doc-due-date" type="date" className={inputCls} {...f("due_date")} /></label>
          )}
          {["purchase_orders", "sales_orders"].includes(entity) && (
            <label className="space-y-1.5"><span className="text-xs font-medium text-slate-600">Warehouse</span>
              <RefSelect testid="doc-warehouse-select" entity="warehouses" value={doc.warehouse_id} onChange={(v) => setDoc({ ...doc, warehouse_id: v })} /></label>
          )}
          {entity === "bills" && <label className="space-y-1.5"><span className="text-xs font-medium text-slate-600">Vendor invoice no.</span><input data-testid="doc-vendor-ref" className={inputCls} {...f("vendor_ref")} /></label>}
          <p className="self-end text-xs text-slate-500 lg:col-span-4" data-testid="doc-supply-type">
            {intra ? `Intra-state supply (${orgState}) → CGST + SGST` : `Inter-state supply to ${doc.place_of_supply} → IGST`}
          </p>
        </div>
      </Panel>
      <Panel title="Line items" action={<Button type="button" size="sm" variant="outline" data-testid="add-line-button" onClick={() => setDoc({ ...doc, lines: [...doc.lines, { ...blank }] })}><Plus className="mr-1 h-4 w-4" />Add line</Button>}>
        <div className="overflow-x-auto scroll-thin">
          <table className="w-full min-w-[860px]">
            <thead><tr className="bg-slate-50 text-left text-xs font-semibold uppercase tracking-wider text-slate-500">
              <th className="p-2 pl-3">Item</th><th className="p-2">HSN/SAC</th><th className="p-2 text-right">Qty</th><th className="p-2 text-right">Rate ₹</th>
              <th className="p-2 text-right">Disc %</th><th className="p-2">GST</th><th className="p-2 text-right">Amount</th><th />
            </tr></thead>
            <tbody>{doc.lines.map((l, i) => <LineRow key={i} l={l} i={i} items={items} set={setLine} computed={totals.out[i]} remove={(j) => setDoc({ ...doc, lines: doc.lines.filter((_, k) => k !== j) })} />)}</tbody>
          </table>
        </div>
        <Totals t={totals} intra={intra} />
      </Panel>
      <Panel title="Notes"><div className="p-4"><textarea data-testid="doc-notes" rows={3} className={inputCls} {...f("notes")} placeholder="Terms, delivery notes…" /></div></Panel>
    </form>
  );
}

export function Totals({ t, intra }) {
  const row = (l, v, b, tid) => (
    <div className={`flex justify-between gap-8 py-1 ${b ? "border-t border-slate-200 pt-2 text-base font-bold text-slate-900" : "text-sm text-slate-600"}`}>
      <span>{l}</span><span className="font-num" data-testid={tid}>{inr(v)}</span>
    </div>
  );
  return (
    <div className="flex justify-end p-4 sm:p-5">
      <div className="w-full max-w-xs">
        {row("Taxable value", t.sub ?? t.subtotal, false, "total-taxable")}
        {intra ? <>{row("CGST", t.cgst, false, "total-cgst")}{row("SGST", t.sgst, false, "total-sgst")}</> : row("IGST", t.igst, false, "total-igst")}
        {row("Grand total", t.total, true, "total-grand")}
      </div>
    </div>
  );
}
