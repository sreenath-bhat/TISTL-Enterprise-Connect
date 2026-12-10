const inrFmt = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 2 });
const numFmt = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 2 });

export const inr = (v) => (v === null || v === undefined || v === "" ? "—" : inrFmt.format(Number(v)));
export const num = (v) => (v === null || v === undefined || v === "" ? "—" : numFmt.format(Number(v)));
export const compactInr = (v) => {
  const n = Number(v || 0);
  if (Math.abs(n) >= 1e7) return `₹${(n / 1e7).toFixed(2)} Cr`;
  if (Math.abs(n) >= 1e5) return `₹${(n / 1e5).toFixed(2)} L`;
  return inr(n);
};
export const fdate = (v) => {
  if (!v) return "—";
  const d = new Date(v.length <= 10 ? `${v}T00:00:00` : v);
  if (isNaN(d)) return v;
  return d.toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric", timeZone: "Asia/Kolkata" });
};
export const fdatetime = (v) =>
  v ? new Date(v).toLocaleString("en-IN", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", timeZone: "Asia/Kolkata" }) : "—";
export const label = (s) => (s || "").toString().replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase()).replace(/\bHr\b/g, "HR").replace(/\bCrm\b/g, "CRM").replace(/\b(Pan|Gst|Gstin|Msme|Nda|Ifsc|Tds|Id|Sso|Pf|Esi|Hsn)\b/g, (w) => w.toUpperCase());
export const flocal = (v) => (v ? new Date(v).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" }) : "");

const TONES = {
  green: "bg-emerald-50 text-emerald-700 border-emerald-200",
  amber: "bg-yellow-50 text-yellow-700 border-yellow-200",
  red: "bg-red-50 text-red-700 border-red-200",
  blue: "bg-sky-50 text-sky-700 border-sky-200",
  slate: "bg-slate-100 text-slate-600 border-slate-200",
  dark: "bg-slate-900 text-white border-slate-900",
};
const STATUS_TONE = {
  approved: "green", paid: "green", posted: "blue", won: "green", closed_won: "green", converted: "green", done: "green", resolved: "green",
  fulfilled: "green", received: "green", accepted: "dark", billed: "dark", invoiced: "dark", active: "green", published: "green", met: "green",
  pending_approval: "amber", pending: "amber", submitted: "amber", partially_paid: "amber", partially_received: "amber", qualified: "blue",
  in_progress: "blue", review: "amber", on_track: "blue", confirmed: "blue", open: "blue",
  expired: "red", suspended: "red", absent: "red", finalized: "dark", final: "dark", present: "green", completed: "green", half_day: "amber", manager_review: "amber", self_review: "blue",
  rejected: "red", lost: "red", closed_lost: "red", revoked: "red", breached: "red", urgent: "red", high: "amber",
};
export const tone = (s) => TONES[STATUS_TONE[s] || "slate"];

export function toCsv(columns, rows) {
  const esc = (v) => {
    let s = v === null || v === undefined ? "" : String(v);
    if (/^[=+\-@\t\r]/.test(s)) s = `'${s}`;
    return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  return [columns.map(label).map(esc).join(","), ...rows.map((r) => columns.map((c) => esc(r[c])).join(","))].join("\n");
}

export function download(name, text, type = "text/csv") {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}
