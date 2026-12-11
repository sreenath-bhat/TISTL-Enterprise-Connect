import { useState } from "react";
import { toast } from "sonner";
import { QRCodeSVG } from "qrcode.react";
import { Download, FileCheck2, Truck } from "lucide-react";
import { Button } from "@/components/ui/button";
import FormDialog from "@/components/common/FormDialog";
import { Panel } from "@/components/common/ui";
import { errMsg, useApi, useFetch } from "@/lib/api";
import { fdate } from "@/lib/format";

const IRN_FIELDS = [{ key: "irn", label: "IRN (64 characters from the IRP)", required: true }, { key: "ack_no", label: "Acknowledgement no.", required: true },
  { key: "ack_date", type: "date", label: "Acknowledgement date", required: true }, { key: "signed_qr", type: "textarea", label: "Signed QR code text (optional — printed as the QR)" }];
const EWB_FIELDS = [{ key: "ewb_no", label: "E-way bill no. (12 digits)", required: true }, { key: "ewb_date", type: "date", label: "Generated on" },
  { key: "valid_until", type: "date", label: "Valid until", required: true }, { key: "vehicle_no", label: "Vehicle no." }, { key: "transporter", label: "Transporter" },
  { key: "distance_km", type: "number", label: "Distance (km)" }];

export function IrnPrint({ rec }) {
  if (!rec.irn || rec.irn_cancelled) return null;
  return (
    <div className="flex items-center gap-4 border-t border-slate-100 p-5 text-xs" data-testid="doc-irn-block">
      <QRCodeSVG value={rec.irn_signed_qr || rec.irn} size={96} />
      <div className="min-w-0 space-y-0.5 text-slate-600">
        <p className="break-all"><strong>IRN</strong> {rec.irn}</p>
        <p><strong>Ack no.</strong> {rec.irn_ack_no} · <strong>Ack date</strong> {fdate(rec.irn_ack_date)}</p>
        {rec.ewb_no && <p><strong>E-way bill</strong> {rec.ewb_no} · valid until {fdate(rec.ewb_valid_until)}{rec.ewb_vehicle_no ? ` · ${rec.ewb_vehicle_no}` : ""}</p>}
      </div>
    </div>
  );
}

export default function EInvoicePanel({ rec, reload }) {
  const { api, me } = useApi();
  const { data: s } = useFetch("/einvoice/settings");
  const [dlg, setDlg] = useState(null);
  if (!s || !(s.einvoice_enabled || s.eway_enabled) || !["posted", "partially_paid", "paid"].includes(rec.status) || !["admin", "finance"].includes(me.user.role)) return null;
  const run = async (fn, ok) => { try { await fn(); toast.success(ok); setDlg(null); reload(); } catch (e) { toast.error(errMsg(e)); throw e; } };
  const download = async () => {
    try {
      const { data } = await api.get(`/invoices/${rec.id}/einvoice-json`);
      const a = Object.assign(document.createElement("a"), { href: URL.createObjectURL(new Blob([JSON.stringify([data.json], null, 2)], { type: "application/json" })), download: data.filename });
      a.click();
      data.warnings.forEach((w) => toast.warning(w));
    } catch (e) { toast.error(errMsg(e)); }
  };
  const cancel = () => { const reason = window.prompt("Reason for cancelling the IRN (also cancel it on the IRP within 24 hours)"); if (reason) run(() => api.post(`/invoices/${rec.id}/einvoice/cancel`, { reason }), "IRN marked cancelled").catch(() => {}); };
  const active = rec.irn && !rec.irn_cancelled;
  return (
    <Panel title="GST e-invoice & e-way bill" testid="einvoice-panel" className="no-print">
      <div className="grid gap-4 p-5 text-sm sm:grid-cols-2">
        {s.einvoice_enabled && (
          <div className="space-y-2" data-testid="einvoice-irn-section">
            <p className="flex items-center gap-1.5 font-semibold text-slate-900"><FileCheck2 className="h-4 w-4 text-yellow-600" />E-invoice (IRN)</p>
            {active ? <p className="break-all text-xs text-slate-600" data-testid="einvoice-irn">IRN {rec.irn}<br />Ack {rec.irn_ack_no} · {fdate(rec.irn_ack_date)}</p>
              : <p className="text-xs text-slate-500">{rec.irn_cancelled ? `Previous IRN cancelled: ${rec.irn_cancel_reason}. ` : ""}Download the JSON, upload it on the e-invoice portal, then enter the IRN here.</p>}
            <div className="flex flex-wrap gap-2">
              {!active && <Button size="sm" variant="outline" onClick={download} data-testid="einvoice-download"><Download className="mr-1 h-3.5 w-3.5" />E-invoice JSON</Button>}
              {!active && <Button size="sm" className="bg-yellow-400 text-slate-900 hover:bg-yellow-300" onClick={() => setDlg("irn")} data-testid="einvoice-enter-irn">Enter IRN</Button>}
              {active && <Button size="sm" variant="outline" className="text-red-700" onClick={cancel} data-testid="einvoice-cancel-irn">Cancel IRN</Button>}
            </div>
          </div>
        )}
        {s.eway_enabled && (
          <div className="space-y-2" data-testid="einvoice-ewb-section">
            <p className="flex items-center gap-1.5 font-semibold text-slate-900"><Truck className="h-4 w-4 text-yellow-600" />E-way bill</p>
            {rec.ewb_no ? <p className="text-xs text-slate-600" data-testid="einvoice-ewb">{rec.ewb_no} · valid until {fdate(rec.ewb_valid_until)}{rec.ewb_vehicle_no ? ` · ${rec.ewb_vehicle_no}` : ""}</p>
              : <p className="text-xs text-slate-500">{rec.total >= s.eway_threshold ? `Needed when goods worth over ₹${s.eway_threshold.toLocaleString("en-IN")} move.` : "Usually not needed below the threshold."}</p>}
            <Button size="sm" variant="outline" onClick={() => setDlg("ewb")} data-testid="einvoice-enter-ewb">{rec.ewb_no ? "Update e-way bill" : "Enter e-way bill"}</Button>
          </div>
        )}
      </div>
      {dlg && <FormDialog open onOpenChange={(o) => !o && setDlg(null)} title={dlg === "irn" ? "Record IRN" : "Record e-way bill"} testid={`einvoice-${dlg}-dialog`}
        fields={dlg === "irn" ? IRN_FIELDS : EWB_FIELDS} initial={dlg === "ewb" ? { ewb_no: rec.ewb_no, valid_until: rec.ewb_valid_until, vehicle_no: rec.ewb_vehicle_no, transporter: rec.ewb_transporter } : {}}
        onSubmit={(b) => run(() => api.put(`/invoices/${rec.id}/${dlg === "irn" ? "einvoice" : "eway"}`, b), dlg === "irn" ? "IRN saved" : "E-way bill saved")} />}
    </Panel>
  );
}

export function EInvoiceSettings() {
  const { api, me } = useApi();
  const { data, reload } = useFetch("/einvoice/settings");
  if (!data || me.user.role !== "admin") return null;
  const set = async (k, v) => { try { await api.put("/einvoice/settings", { [k]: v }); toast.success("E-invoicing settings saved"); reload(); } catch (e) { toast.error(errMsg(e)); } };
  return (
    <Panel title="GST e-invoicing" testid="einvoice-settings">
      <div className="space-y-3 p-5 text-sm">
        <label className="flex items-center gap-2"><input type="checkbox" className="h-4 w-4 accent-yellow-600" checked={data.einvoice_enabled} onChange={(e) => set("einvoice_enabled", e.target.checked)} data-testid="einvoice-enable" />Show e-invoice (IRN) fields on invoices</label>
        <label className="flex items-center gap-2"><input type="checkbox" className="h-4 w-4 accent-yellow-600" checked={data.eway_enabled} onChange={(e) => set("eway_enabled", e.target.checked)} data-testid="eway-enable" />Show e-way bill fields on invoices</label>
        <label className="flex items-center gap-2">E-way bill reminder above ₹<input type="number" className="h-8 w-28 rounded-md border border-slate-200 px-2" defaultValue={data.eway_threshold} onBlur={(e) => Number(e.target.value) !== data.eway_threshold && set("eway_threshold", Number(e.target.value))} data-testid="eway-threshold" /></label>
        <p className="text-xs text-slate-500">The app prepares the e-invoice JSON; you upload it on the government portal (or your GST software) and record the IRN and e-way bill number back here.</p>
      </div>
    </Panel>
  );
}
