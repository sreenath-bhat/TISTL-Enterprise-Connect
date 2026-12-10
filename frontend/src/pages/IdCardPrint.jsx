import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import axios from "axios";
import { BadgeCheck, ShieldAlert } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { CardBack, CardFront } from "@/components/idcard/IdCard";
import { errMsg, useApi, useFetch } from "@/lib/api";
import { fdate } from "@/lib/format";

export function IdCardPrint() {
  const { id } = useParams();
  const { api, me } = useApi();
  const card = useFetch(`/v1/id_cards/${id}`, [id]);
  const s = useFetch("/hr/id-card/settings");
  if (card.error || s.error) return <p className="p-8 text-sm text-red-600">{card.error || s.error}</p>;
  if (!card.data || !s.data || !me) return <p className="p-8 text-sm text-slate-500">Preparing card…</p>;
  const land = s.data.orientation === "landscape";
  const print = async () => {
    window.print();
    if (["admin", "hr"].includes(me.user.role) && window.confirm("Did the card print correctly? Click OK to record the print.")) { try { await api.post(`/v1/id_cards/${id}/actions/printed`, {}); } catch (e) { toast.error(errMsg(e)); } }
  };
  return (
    <div className="min-h-screen bg-slate-100 p-6 print:bg-white print:p-0">
      <style>{`@media print { @page { size: ${land ? "85.6mm 54mm" : "54mm 85.6mm"}; margin: 0; } .id-print-page { break-after: page; } }`}</style>
      <div className="no-print mx-auto mb-6 flex max-w-xl flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-slate-600">Card printer: choose card size CR80, margins none, print both sides (page 1 front, page 2 back).</p>
        <Button className="bg-yellow-400 text-slate-900 hover:bg-yellow-300" onClick={print} data-testid="id-print-now-button">Print</Button>
      </div>
      <div className="flex flex-wrap justify-center gap-6 print:block">
        <div className="id-print-page shadow-xl print:shadow-none"><CardFront card={card.data} s={s.data} /></div>
        <div className="id-print-page shadow-xl print:shadow-none"><CardBack card={card.data} s={s.data} /></div>
      </div>
    </div>
  );
}

export function VerifyId() {
  const { token } = useParams();
  const [d, setD] = useState(null);
  const [err, setErr] = useState(null);
  useEffect(() => { axios.get(`${process.env.REACT_APP_BACKEND_URL}/api/public/id-cards/${token}`).then((r) => setD(r.data)).catch((e) => setErr(errMsg(e))); }, [token]);
  const ok = d?.valid;
  return (
    <div className="grid min-h-screen place-items-center bg-slate-50 p-4">
      <div className="w-full max-w-sm rounded-xl border border-slate-200 bg-white p-6 text-center shadow-sm" data-testid="verify-id-card">
        {!d && !err && <p className="text-sm text-slate-500">Checking card…</p>}
        {err && <><ShieldAlert className="mx-auto h-12 w-12 text-red-600" /><p className="mt-3 font-semibold text-red-700" data-testid="verify-result">{err}</p></>}
        {d && (
          <>
            {ok ? <BadgeCheck className="mx-auto h-12 w-12 text-emerald-600" /> : <ShieldAlert className="mx-auto h-12 w-12 text-red-600" />}
            <p className={`mt-3 text-lg font-bold ${ok ? "text-emerald-700" : "text-red-700"}`} data-testid="verify-result">{ok ? "Valid employee ID card" : `Card ${d.status}`}</p>
            <p className="mt-4 text-xl font-semibold text-slate-900" data-testid="verify-name">{d.name}</p>
            <p className="text-sm text-slate-600">{d.designation}</p>
            <p className="mt-1 text-sm font-medium text-slate-800">{d.company}</p>
            <p className="mt-4 text-xs text-slate-500">{d.card_number} · {d.employee_number} · valid until {fdate(d.valid_until)}</p>
          </>
        )}
      </div>
    </div>
  );
}
