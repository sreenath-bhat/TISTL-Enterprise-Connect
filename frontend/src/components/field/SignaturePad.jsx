import { useEffect, useRef, useState } from "react";
import { Eraser } from "lucide-react";
import { Button } from "@/components/ui/button";

export default function SignaturePad({ onChange }) {
  const ref = useRef(null);
  const drawing = useRef(false);
  const drawn = useRef(false);
  const [empty, setEmpty] = useState(true);
  const setup = () => {
    const c = ref.current;
    if (!c) return;
    const ratio = window.devicePixelRatio || 1;
    c.width = c.offsetWidth * ratio;
    c.height = c.offsetHeight * ratio;
    const ctx = c.getContext("2d");
    ctx.scale(ratio, ratio);
    ctx.lineWidth = 2.2;
    ctx.lineCap = "round";
    ctx.strokeStyle = "#0B1220";
  };
  useEffect(() => {
    setup();
    const onResize = () => { setup(); drawn.current = false; setEmpty(true); onChange(null); };
    window.addEventListener("orientationchange", onResize);
    return () => window.removeEventListener("orientationchange", onResize);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const pos = (e) => { const r = ref.current.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
  const down = (e) => { e.preventDefault(); ref.current.setPointerCapture(e.pointerId); drawing.current = true; const ctx = ref.current.getContext("2d"); ctx.beginPath(); ctx.moveTo(...pos(e)); };
  const move = (e) => { if (!drawing.current) return; const ctx = ref.current.getContext("2d"); ctx.lineTo(...pos(e)); ctx.stroke(); drawn.current = true; if (empty) setEmpty(false); };
  const up = () => {
    if (!drawing.current) return;
    drawing.current = false;
    ref.current.toBlob((b) => onChange(b && drawn.current ? new File([b], "signature.png", { type: "image/png" }) : null), "image/png");
  };
  const clear = () => { const c = ref.current; c.getContext("2d").clearRect(0, 0, c.width, c.height); drawn.current = false; setEmpty(true); onChange(null); };
  return (
    <div className="space-y-1.5">
      <canvas ref={ref} className="h-40 w-full touch-none rounded-lg border-2 border-dashed border-slate-300 bg-white" onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerLeave={up}
        data-testid="signature-pad" />
      <div className="flex items-center justify-between text-xs text-slate-500">
        <span>{empty ? "Customer signs here with a finger or stylus" : "Signed"}</span>
        <Button type="button" size="sm" variant="ghost" onClick={clear} data-testid="signature-clear"><Eraser className="mr-1 h-3.5 w-3.5" />Clear</Button>
      </div>
    </div>
  );
}
