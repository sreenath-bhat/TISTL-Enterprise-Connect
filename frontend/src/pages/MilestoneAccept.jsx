import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import axios from "axios";
import { Button } from "@/components/ui/button";

const API = `${process.env.REACT_APP_BACKEND_URL}/api/public/milestone-acceptance`;
const inr = (v) => `₹${Number(v || 0).toLocaleString("en-IN")}`;

export default function MilestoneAccept() {
  const { token } = useParams();
  const [ms, setMs] = useState(null);
  const [err, setErr] = useState("");
  const [name, setName] = useState("");
  const [comment, setComment] = useState("");
  const [done, setDone] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { axios.get(`${API}/${token}`).then((r) => setMs(r.data)).catch((e) => setErr(e.response?.data?.detail || "Link not found")); }, [token]);
  const decide = async (decision) => {
    setBusy(true);
    try { const r = await axios.post(`${API}/${token}`, { decision, name, comment }); setDone(r.data.status); } catch (e) { setErr(e.response?.data?.detail || "Could not save"); } finally { setBusy(false); }
  };
  const box = "mx-auto mt-10 max-w-lg rounded-xl border border-slate-200 bg-white p-6 shadow-sm";
  if (done) return <div className={box} data-testid="ms-accept-done"><h1 className="text-xl font-semibold">{done === "accepted" ? "Thank you — milestone accepted" : "Thanks — we'll rework this milestone"}</h1></div>;
  if (!ms) return <div className={box} data-testid="ms-accept-error">{err || "Loading…"}</div>;
  return (
    <div className="min-h-screen bg-slate-50 px-4">
      <div className={box} data-testid="ms-accept-page">
        <p className="text-xs uppercase tracking-wider text-yellow-700">{ms.company} · milestone sign-off</p>
        <h1 className="mt-1 text-2xl font-semibold text-slate-900" data-testid="ms-accept-name">{ms.milestone}</h1>
        <p className="mt-1 text-sm text-slate-600">Project {ms.project} · {inr(ms.amount)} (before GST){ms.completed_on && ` · completed ${ms.completed_on}`}</p>
        <label className="mt-5 block text-sm">Your name
          <input className="mt-1 w-full rounded-md border px-3 py-2" value={name} onChange={(e) => setName(e.target.value)} data-testid="ms-accept-signer" /></label>
        <label className="mt-3 block text-sm">Comments (required if rejecting)
          <textarea rows={3} className="mt-1 w-full rounded-md border px-3 py-2" value={comment} onChange={(e) => setComment(e.target.value)} data-testid="ms-accept-comment" /></label>
        {err && <p className="mt-2 text-sm text-red-600" data-testid="ms-accept-msg">{err}</p>}
        <div className="mt-5 flex gap-2">
          <Button disabled={busy} className="bg-emerald-600 hover:bg-emerald-700" onClick={() => decide("accept")} data-testid="ms-accept-button">Accept milestone</Button>
          <Button disabled={busy} variant="outline" onClick={() => decide("reject")} data-testid="ms-reject-button">Needs changes</Button>
        </div>
      </div>
    </div>
  );
}
