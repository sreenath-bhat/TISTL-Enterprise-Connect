import { useEffect, useRef, useState } from "react";
import { Camera, RefreshCw, Upload } from "lucide-react";
import { Button } from "@/components/ui/button";

export default function SelfieCamera({ onConfirm, onSkip, busy, assisted = false }) {
  const video = useRef(null);
  const stream = useRef(null);
  const [shot, setShot] = useState(null);
  const [err, setErr] = useState(null);
  const [skip, setSkip] = useState(false);
  const [reason, setReason] = useState("");
  const stop = () => { stream.current?.getTracks().forEach((t) => t.stop()); stream.current = null; };
  const start = async () => {
    setErr(null);
    try {
      stream.current = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "user", width: { ideal: 960 } }, audio: false });
      if (video.current) { video.current.srcObject = stream.current; await video.current.play().catch(() => {}); }
    } catch (e) { setErr(e?.name === "NotAllowedError" ? "Camera permission was refused." : "No camera is available on this device."); }
  };
  useEffect(() => { start(); return stop; }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const capture = () => {
    const v = video.current;
    const c = document.createElement("canvas");
    const side = Math.min(v.videoWidth, v.videoHeight);
    c.width = c.height = 640;
    c.getContext("2d").drawImage(v, (v.videoWidth - side) / 2, (v.videoHeight - side) / 2, side, side, 0, 0, 640, 640);
    c.toBlob((b) => { setShot({ blob: b, url: URL.createObjectURL(b) }); stop(); }, "image/jpeg", 0.88);
  };
  const retake = () => { setShot(null); start(); };
  const pickFile = (f) => f && setShot({ blob: f, url: URL.createObjectURL(f) });
  return (
    <div className="space-y-4" data-testid="selfie-camera">
      <div className="relative mx-auto aspect-square w-full max-w-sm overflow-hidden rounded-2xl bg-slate-900">
        {shot ? <img src={shot.url} alt="Your photo" className="h-full w-full object-cover" data-testid="selfie-preview" />
          : <video ref={video} playsInline muted className="h-full w-full scale-x-[-1] object-cover" data-testid="selfie-video" />}
        {!shot && !err && <div className="pointer-events-none absolute inset-8 rounded-full border-2 border-dashed border-yellow-300/70" />}
        {err && !shot && <p className="absolute inset-0 grid place-items-center p-6 text-center text-sm text-slate-200" data-testid="selfie-error">{err}</p>}
      </div>
      {!shot && !err && <Button type="button" className="h-12 w-full bg-yellow-400 text-base text-slate-900 hover:bg-yellow-300" onClick={capture} data-testid="selfie-capture"><Camera className="mr-2 h-5 w-5" />Take photo</Button>}
      {shot && (
        <div className="grid grid-cols-2 gap-3">
          <Button type="button" variant="outline" className="h-12" onClick={retake} data-testid="selfie-retake"><RefreshCw className="mr-2 h-4 w-4" />Retake</Button>
          <Button type="button" disabled={busy} className="h-12 bg-yellow-400 text-slate-900 hover:bg-yellow-300" onClick={() => onConfirm(shot.blob)} data-testid="selfie-use">Use this photo</Button>
        </div>
      )}
      {!shot && (
        <label className="flex cursor-pointer items-center justify-center gap-2 rounded-lg border border-dashed border-slate-300 p-3 text-sm text-slate-600" data-testid="selfie-file-label">
          <Upload className="h-4 w-4" />{err ? "Use the phone's camera app instead" : "Or upload a photo"}
          <input type="file" accept="image/jpeg,image/png,image/webp" capture="user" className="hidden" onChange={(e) => pickFile(e.target.files?.[0])} data-testid="selfie-file-input" />
        </label>
      )}
      {onSkip && !skip && <button type="button" className="w-full text-center text-sm font-medium text-slate-500 underline" onClick={() => setSkip(true)} data-testid="selfie-skip-open">{assisted ? "Visitor can't be photographed" : "I can't take a photo"}</button>}
      {onSkip && skip && (
        <div className="space-y-2 rounded-lg bg-slate-50 p-3" data-testid="selfie-skip-form">
          <select className="h-11 w-full rounded-md border border-slate-300 bg-white px-3 text-sm" value={reason} onChange={(e) => setReason(e.target.value)} data-testid="selfie-skip-reason">
            <option value="">Choose a reason…</option>
            {["Camera not working", "No camera on my device", "Prefer reception to take the photo", "Religious or medical reason", "Other"].map((r) => <option key={r}>{r}</option>)}
          </select>
          <p className="text-xs text-slate-500">Reception will check your identity in person instead.</p>
          <Button type="button" disabled={!reason || busy} className="h-11 w-full" variant="outline" onClick={() => onSkip(reason)} data-testid="selfie-skip-confirm">Continue without photo</Button>
        </div>
      )}
    </div>
  );
}
