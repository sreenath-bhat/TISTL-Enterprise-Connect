import { useApi, useFetch } from "@/lib/api";
import { useFileUrl } from "@/lib/files";

const ONES = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen",
  "Seventeen", "Eighteen", "Nineteen"];
const TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"];

function two(n) { return n < 20 ? ONES[n] : `${TENS[Math.floor(n / 10)]}${n % 10 ? ` ${ONES[n % 10]}` : ""}`; }
function three(n) { const h = Math.floor(n / 100), r = n % 100; return [h ? `${ONES[h]} Hundred` : "", r ? two(r) : ""].filter(Boolean).join(" "); }

export function amountInWords(value) {
  const amt = Math.round(Math.abs(Number(value) || 0) * 100);
  let rupees = Math.floor(amt / 100);
  const paise = amt % 100;
  const parts = [];
  for (const [unit, size] of [["Crore", 10000000], ["Lakh", 100000], ["Thousand", 1000]]) {
    const q = Math.floor(rupees / size);
    if (q) { parts.push(`${q >= 100 ? amountInWords(q).replace(/^Rupees | Only$/g, "") : two(q)} ${unit}`); rupees %= size; }
  }
  if (rupees) parts.push(three(rupees));
  const words = parts.join(" ") || "Zero";
  return `Rupees ${words}${paise ? ` and ${two(paise)} Paise` : ""} Only`;
}

export function BillTo({ rec, org }) {
  const acct = useFetch(rec.account_id ? `/v1/accounts/${rec.account_id}` : null, [rec.account_id]);
  const a = acct.data || {};
  const shipOn = org?.invoice_show_ship_to !== false;
  const hasShip = rec.ship_to_name || rec.ship_to_address;
  return (
    <>
      <div>
        <p className="text-xs font-semibold uppercase tracking-wider text-slate-400">Bill to</p>
        <p className="mt-1 font-semibold text-slate-900" data-testid="doc-party">{rec.account_name}</p>
        {(a.address || a.city) && <p className="text-xs text-slate-500" data-testid="doc-bill-address">{[a.address, a.city, a.state].filter(Boolean).join(", ")}</p>}
        {a.gstin && <p className="font-num text-xs text-slate-500">GSTIN {a.gstin}</p>}
        <p className="text-xs text-slate-500">Place of supply: {rec.place_of_supply} ({rec.supply_type === "intra" ? "CGST+SGST" : "IGST"})</p>
      </div>
      {shipOn && (
        <div data-testid="doc-ship-to">
          <p className="text-xs font-semibold uppercase tracking-wider text-slate-400">Ship to</p>
          {hasShip ? (
            <>
              <p className="mt-1 font-semibold text-slate-900">{rec.ship_to_name || rec.account_name}</p>
              <p className="text-xs text-slate-500">{[rec.ship_to_address, rec.ship_to_state].filter(Boolean).join(", ")}</p>
              {rec.ship_to_gstin && <p className="font-num text-xs text-slate-500">GSTIN {rec.ship_to_gstin}</p>}
            </>
          ) : <p className="mt-1 text-xs text-slate-500">Same as bill-to address</p>}
        </div>
      )}
    </>
  );
}

export function InvoiceFooter({ rec, org }) {
  const { api } = useApi();
  const sig = useFileUrl(api, org?.invoice_show_signatory !== false ? org?.signature_file_id : null);
  const bank = org?.invoice_show_bank !== false && org?.bank_account_number;
  return (
    <div className="space-y-4 border-t border-slate-100 p-5 text-sm sm:p-6">
      <p data-testid="doc-amount-words"><span className="text-xs font-semibold uppercase tracking-wider text-slate-400">Amount in words </span><br /><strong>{amountInWords(rec.total)}</strong></p>
      <div className="grid gap-6 sm:grid-cols-2">
        <div className="space-y-3">
          {bank && (
            <div data-testid="doc-bank-details">
              <p className="text-xs font-semibold uppercase tracking-wider text-slate-400">Bank details for payment</p>
              <dl className="mt-1 grid grid-cols-[auto_1fr] gap-x-3 text-xs text-slate-700">
                <dt className="text-slate-400">Beneficiary</dt><dd>{org.bank_account_name || org.legal_name || org.name}</dd>
                <dt className="text-slate-400">Bank</dt><dd>{org.bank_name}{org.bank_branch ? `, ${org.bank_branch}` : ""}</dd>
                <dt className="text-slate-400">Account no.</dt><dd className="font-num">{org.bank_account_number}</dd>
                <dt className="text-slate-400">IFSC</dt><dd className="font-num">{org.bank_ifsc}</dd>
                {org.upi_id && <><dt className="text-slate-400">UPI</dt><dd>{org.upi_id}</dd></>}
              </dl>
            </div>
          )}
          {org?.invoice_terms && <p className="whitespace-pre-wrap text-xs text-slate-500" data-testid="doc-terms">{org.invoice_terms}</p>}
        </div>
        {org?.invoice_show_signatory !== false && (
          <div className="flex flex-col items-end justify-end text-right" data-testid="doc-signatory">
            <p className="font-semibold text-slate-900">For {org?.legal_name || org?.name}</p>
            <div className="my-2 flex h-16 items-end">{sig && <img src={sig} alt="" className="max-h-16 object-contain" />}</div>
            <p className="border-t border-slate-300 pt-1 text-xs text-slate-600">Authorised Signatory{org?.signatory_name ? ` — ${org.signatory_name}` : ""}</p>
            {org?.signatory_designation && <p className="text-xs text-slate-500">{org.signatory_designation}</p>}
          </div>
        )}
      </div>
    </div>
  );
}
