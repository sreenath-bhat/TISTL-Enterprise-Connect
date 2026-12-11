import { QRCodeSVG } from "qrcode.react";
import { UserRound } from "lucide-react";
import { useApi } from "@/lib/api";
import { useFileUrl } from "@/lib/files";
import { logoUrl } from "@/lib/theme";
import { fdate } from "@/lib/format";

const LABELS = { designation: "", department_name: "Dept", number: "Emp ID", blood_group: "Blood", phone: "Phone", emergency_contact: "Emergency", valid_until: "Valid till", date_of_joining: "Joined" };
export const verifyUrl = (token) => `${window.location.origin}/verify/id/${token}`;
const size = (o) => (o === "landscape" ? { width: "85.6mm", height: "54mm" } : { width: "54mm", height: "85.6mm" });

function value(card, k) {
  const v = k === "number" ? card.employee_number : card[k];
  return k === "valid_until" || k === "date_of_joining" ? (v ? fdate(v) : "") : v;
}

function Photo({ src, shape, dims }) {
  const r = shape === "circle" ? "9999px" : "2mm";
  return (
    <div className="shrink-0 overflow-hidden bg-slate-200" style={{ ...dims, borderRadius: r, border: "0.6mm solid white", boxShadow: "0 0.4mm 1.2mm rgba(0,0,0,.25)" }}>
      {src ? <img src={src} alt="" className="h-full w-full object-cover" data-testid="id-card-photo" /> : <div className="grid h-full w-full place-items-center text-slate-400"><UserRound style={{ width: "60%", height: "60%" }} /></div>}
    </div>
  );
}

export function CardFront({ card, s, testid = "id-card-front", urls }) {
  const { api } = useApi() || {};
  const bg = useFileUrl(api, urls ? null : s.template_file_id) || urls?.template;
  const photo = useFileUrl(api, urls ? null : card.photo_file_id) || urls?.photo;
  const logo = urls ? urls.logo : s.logo_file_id && logoUrl(s.logo_file_id);
  const land = s.orientation === "landscape";
  const rows = (s.fields || []).filter((k) => k !== "designation" && value(card, k));
  return (
    <div className="id-card relative shrink-0 overflow-hidden bg-white shadow-md ring-1 ring-slate-200 print:shadow-none print:ring-0" style={{ ...size(s.orientation), color: s.text_color, fontFamily: "'IBM Plex Sans', system-ui, sans-serif" }} data-testid={testid}>
      {bg ? <img src={bg} alt="" className="absolute inset-0 h-full w-full object-cover" data-testid="id-card-template" />
        : <div className="absolute inset-x-0 top-0" style={{ height: land ? "12mm" : "20mm", background: s.accent_color }} />}
      <div className="relative flex items-center gap-[1.5mm]" style={{ padding: "2.5mm 3mm" }}>
        {s.show_logo && logo && <img src={logo} alt="" style={{ height: "6mm" }} className="object-contain" />}
        {!bg && <span style={{ fontSize: "2.6mm", fontWeight: 700, lineHeight: 1.1 }}>{s.company}</span>}
      </div>
      <div className={`relative ${land ? "flex gap-[3mm]" : "flex flex-col items-center text-center"}`} style={{ padding: "0 3mm", marginTop: land ? "1mm" : "4mm" }}>
        <Photo src={photo} shape={s.photo_shape} dims={land ? { width: "20mm", height: "24mm" } : { width: "24mm", height: "28mm" }} />
        <div className={land ? "min-w-0 flex-1" : "mt-[2.5mm] w-full"}>
          <p style={{ fontSize: "3.6mm", fontWeight: 700, lineHeight: 1.15 }} data-testid="id-card-name">{card.employee_name}</p>
          {(s.fields || []).includes("designation") && <p style={{ fontSize: "2.5mm", marginTop: "0.6mm", opacity: 0.85 }}>{card.designation}</p>}
          <dl style={{ fontSize: "2.2mm", marginTop: "1.6mm", lineHeight: 1.45 }} className={land ? "" : "inline-block text-left"}>
            {rows.map((k) => <div key={k} className="flex gap-[1.2mm]"><dt style={{ opacity: 0.65, minWidth: "11mm" }}>{LABELS[k]}</dt><dd style={{ fontWeight: 600 }} data-testid={`id-card-${k}`}>{value(card, k)}</dd></div>)}
          </dl>
        </div>
      </div>
      {card.token && <div className="absolute bg-white" style={{ right: "2.5mm", bottom: "2.5mm", padding: "0.8mm", borderRadius: "1mm" }}><QRCodeSVG value={verifyUrl(card.token)} size={44} style={{ width: "10mm", height: "10mm" }} /></div>}
      {card.status && card.status !== "active" && <div className="absolute inset-0 grid place-items-center bg-white/70"><span className="rotate-[-20deg] rounded border-2 border-red-600 px-2 text-sm font-black uppercase text-red-600" data-testid="id-card-void">{card.status}</span></div>}
    </div>
  );
}

export function CardBack({ card, s, testid = "id-card-back", urls }) {
  const { api } = useApi() || {};
  const bg = useFileUrl(api, urls ? null : s.back_file_id) || urls?.back;
  return (
    <div className="id-card relative shrink-0 overflow-hidden bg-white shadow-md ring-1 ring-slate-200 print:shadow-none print:ring-0" style={{ ...size(s.orientation), color: s.text_color, fontFamily: "'IBM Plex Sans', system-ui, sans-serif" }} data-testid={testid}>
      {bg && <img src={bg} alt="" className="absolute inset-0 h-full w-full object-cover" />}
      <div className="relative flex h-full flex-col items-center justify-center gap-[2mm] text-center" style={{ padding: "4mm" }}>
        {card.token && <div className="bg-white" style={{ padding: "1mm" }}><QRCodeSVG value={verifyUrl(card.token)} size={96} style={{ width: "20mm", height: "20mm" }} /></div>}
        <p style={{ fontSize: "2mm", opacity: 0.7 }}>Scan to verify · {card.number}</p>
        {card.blood_group && (s.fields || []).includes("blood_group") && <p style={{ fontSize: "2.4mm", fontWeight: 700 }}>Blood group: {card.blood_group}</p>}
        {card.emergency_contact && (s.fields || []).includes("emergency_contact") && <p style={{ fontSize: "2.2mm" }}>Emergency: {card.emergency_contact}</p>}
        <p style={{ fontSize: "2mm", lineHeight: 1.4 }}>{s.back_text}</p>
        <p style={{ fontSize: "2mm", fontWeight: 600, lineHeight: 1.4 }}>{s.company}<br />{s.address}</p>
      </div>
    </div>
  );
}
