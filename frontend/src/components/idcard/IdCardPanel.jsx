import { useRef } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";
import { Camera, Printer, RefreshCw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Panel } from "@/components/common/ui";
import { CardBack, CardFront } from "@/components/idcard/IdCard";
import { errMsg, useApi, useFetch } from "@/lib/api";
import { uploadFile } from "@/lib/files";
import { fdate } from "@/lib/format";

export function CardPair({ card, s }) {
  return (
    <div className="overflow-x-auto"><div className="flex w-max flex-wrap items-start gap-4 p-4 sm:w-auto sm:p-5 sm:[zoom:1.5]">
      <CardFront card={card} s={s} />
      <CardBack card={card} s={s} />
    </div></div>
  );
}

export default function IdCardPanel({ emp, reload }) {
  const { api, me } = useApi();
  const hr = ["admin", "hr"].includes(me.user.role);
  const s = useFetch("/hr/id-card/settings");
  const cards = useFetch(`/v1/id_cards?employee_id=${emp.id}&status=active&limit=1`, [emp.id, emp.photo_file_id]);
  const input = useRef(null);
  const card = cards.data?.items?.[0];
  const self = emp.email === (me.user.email || "").toLowerCase();
  const onPhoto = async (file) => {
    if (!file) return;
    try {
      const f = await uploadFile(api, file);
      await api.put(`/hr/employees/${emp.id}/photo`, { file_id: f.file_id });
      toast.success("Photo updated on the ID card");
      reload?.(); cards.reload();
    } catch (e) { toast.error(errMsg(e)); }
  };
  const issue = async () => {
    try { await api.post(`/hr/employees/${emp.id}/id-card`); toast.success("New ID card issued — the old one no longer verifies"); cards.reload(); reload?.(); } catch (e) { toast.error(errMsg(e)); }
  };
  const action = (
    <div className="flex flex-wrap gap-1.5">
      {(hr || self) && <Button size="sm" variant="outline" onClick={() => input.current?.click()} data-testid="id-photo-button"><Camera className="mr-1 h-3.5 w-3.5" />{emp.photo_file_id ? "Change photo" : "Add photo"}</Button>}
      <input ref={input} type="file" accept="image/png,image/jpeg,image/webp" className="hidden" data-testid="id-photo-input" onChange={(e) => { onPhoto(e.target.files?.[0]); e.target.value = ""; }} />
      {card && self && s.data?.wallet_enabled && <Button size="sm" className="bg-slate-900 text-yellow-400 hover:bg-slate-800" asChild data-testid="id-phone-card-button"><Link to="/my-card">Phone card</Link></Button>}
      {card && <Button size="sm" variant="outline" asChild data-testid="id-print-button"><Link to={`/print/id-card/${card.id}`} target="_blank"><Printer className="mr-1 h-3.5 w-3.5" />Print card</Link></Button>}
      {hr && <Button size="sm" variant="outline" onClick={issue} data-testid="id-issue-button"><RefreshCw className="mr-1 h-3.5 w-3.5" />{card ? "Re-issue" : "Issue card"}</Button>}
    </div>
  );
  return (
    <Panel title="Employee ID card" testid="id-card-panel" action={action}>
      {!s.data || !cards.data ? <p className="p-5 text-sm text-slate-500">Loading card…</p>
        : card ? <><CardPair card={card} s={s.data} /><p className="px-5 pb-4 text-xs text-slate-500" data-testid="id-card-meta">Card {card.number} · issued {fdate(card.issued_on)} · valid until {fdate(card.valid_until)}. The QR code opens a public check that shows whether the card is still valid.</p></>
          : <p className="p-5 text-sm text-slate-500" data-testid="id-card-none">No active ID card. {hr ? "Issue one with the button above." : "Ask HR to issue your card."}</p>}
    </Panel>
  );
}

export function IdCardRecord({ rec }) {
  const s = useFetch("/hr/id-card/settings");
  return (
    <Panel title="Card" testid="id-card-record" action={rec.status === "active" && <Button size="sm" variant="outline" asChild data-testid="id-record-print-button"><Link to={`/print/id-card/${rec.id}`} target="_blank"><Printer className="mr-1 h-3.5 w-3.5" />Print card</Link></Button>}>
      {s.data ? <CardPair card={rec} s={s.data} /> : <p className="p-5 text-sm text-slate-500">Loading…</p>}
    </Panel>
  );
}
