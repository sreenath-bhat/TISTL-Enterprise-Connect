import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Show } from "@clerk/react";
import { RotateCw, Smartphone, WifiOff } from "lucide-react";
import { Button } from "@/components/ui/button";
import { CardBack, CardFront } from "@/components/idcard/IdCard";
import { ApiProvider, errMsg, useApi } from "@/lib/api";
import ClerkAuthProvider from "@/components/auth/ClerkAuthProvider";
import { logoUrl } from "@/lib/theme";

const KEY = "ec_my_id_card";
const toData = (blob) => new Promise((res) => { const r = new FileReader(); r.onload = () => res(r.result); r.readAsDataURL(blob); });

function Refresh({ onCard, onError }) {
  const { api } = useApi();
  useEffect(() => {
    (async () => {
      try {
        const { data } = await api.get("/hr/my-id-card");
        const s = data.settings;
        const grab = async (fid) => (fid ? toData((await api.get(`/files/${fid}`, { responseType: "blob" })).data).catch(() => null) : null);
        const urls = { template: await grab(s.template_file_id), back: await grab(s.back_file_id), photo: await grab(data.card.photo_file_id),
          logo: s.logo_file_id ? await fetch(logoUrl(s.logo_file_id)).then((r) => r.blob()).then(toData).catch(() => null) : null };
        const pack = { card: data.card, settings: s, urls, saved_at: new Date().toISOString() };
        try { localStorage.setItem(KEY, JSON.stringify(pack)); } catch { localStorage.setItem(KEY, JSON.stringify({ ...pack, urls: { ...urls, template: null, back: null } })); }
        onCard(pack);
      } catch (e) {
        if (e.response && [403, 404].includes(e.response.status)) { localStorage.removeItem(KEY); onCard(null); }
        onError(errMsg(e));
      }
    })();
  }, [api]); // eslint-disable-line react-hooks/exhaustive-deps
  return null;
}

export default function MyCard() {
  const [pack, setPack] = useState(() => { try { return JSON.parse(localStorage.getItem(KEY)); } catch { return null; } });
  const [err, setErr] = useState(null);
  const [back, setBack] = useState(false);
  const [install, setInstall] = useState(null);
  useEffect(() => {
    const link = document.querySelector("link[rel=manifest]") || Object.assign(document.createElement("link"), { rel: "manifest" });
    link.href = "/card-manifest.json"; document.head.appendChild(link);
    const apple = Object.assign(document.createElement("link"), { rel: "apple-touch-icon", href: "/card-icon-192.png" }); document.head.appendChild(apple);
    document.title = "My ID card";
    if ("serviceWorker" in navigator) {
      navigator.serviceWorker.register("/card-sw.js").catch(() => {});
      navigator.serviceWorker.ready.then((reg) => {
        const mine = performance.getEntriesByType("resource").map((e) => e.name)
          .filter((u) => u.startsWith(window.location.origin) && /\/static\/|card-icon|card-manifest/.test(u));
        reg.active?.postMessage({ cache: ["/my-card", ...new Set(mine)] });
      });
    }
    const onPrompt = (e) => { e.preventDefault(); setInstall(e); };
    window.addEventListener("beforeinstallprompt", onPrompt);
    return () => window.removeEventListener("beforeinstallprompt", onPrompt);
  }, []);
  const ios = /iphone|ipad|ipod/i.test(navigator.userAgent);
  const standalone = window.matchMedia?.("(display-mode: standalone)").matches || navigator.standalone;
  const land = pack?.settings.orientation === "landscape";
  return (
    <div className="flex min-h-screen flex-col items-center bg-[#0B1220] px-4 py-6 text-white" data-testid="my-card-page">
      {navigator.onLine && <ClerkAuthProvider><Show when="signed-in"><ApiProvider><Refresh onCard={setPack} onError={setErr} /></ApiProvider></Show></ClerkAuthProvider>}
      <p className="text-xs font-semibold uppercase tracking-widest text-yellow-400">Employee ID</p>
      {!pack && (
        <div className="mt-16 max-w-xs text-center text-sm text-slate-300" data-testid="my-card-empty">
          <p>{err || "Sign in once to save your ID card on this phone."}</p>
          <Button asChild className="mt-4 bg-yellow-400 text-slate-900 hover:bg-yellow-300"><Link to="/sign-in?redirect_url=/my-card">Sign in</Link></Button>
        </div>
      )}
      {pack && (
        <>
          <button type="button" onClick={() => setBack(!back)} className="mt-6" style={{ zoom: land ? 1.15 : 1.6 }} data-testid="my-card-flip" aria-label="Flip card">
            {back ? <CardBack card={pack.card} s={pack.settings} urls={pack.urls} testid="my-card-back" /> : <CardFront card={pack.card} s={pack.settings} urls={pack.urls} testid="my-card-front" />}
          </button>
          <p className="mt-4 flex items-center gap-1.5 text-xs text-slate-400"><RotateCw className="h-3.5 w-3.5" />Tap the card to see the {back ? "front" : "back with the QR check"}</p>
          {!navigator.onLine && <p className="mt-2 flex items-center gap-1.5 text-xs text-yellow-300" data-testid="my-card-offline"><WifiOff className="h-3.5 w-3.5" />Offline — showing the card saved on {new Date(pack.saved_at).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" })}</p>}
          {!standalone && (
            <div className="mt-6 w-full max-w-xs rounded-xl border border-white/10 bg-white/5 p-4 text-sm text-slate-200" data-testid="my-card-install">
              <p className="mb-2 flex items-center gap-2 font-semibold text-white"><Smartphone className="h-4 w-4 text-yellow-400" />Keep it on your home screen</p>
              {install ? <Button className="w-full bg-yellow-400 text-slate-900 hover:bg-yellow-300" onClick={() => install.prompt()} data-testid="my-card-install-button">Add to home screen</Button>
                : ios ? <p>In Safari tap <strong>Share</strong> → <strong>Add to Home Screen</strong>.</p> : <p>Open your browser menu (⋮) → <strong>Add to Home screen</strong> or <strong>Install app</strong>.</p>}
              <p className="mt-2 text-xs text-slate-400">Opens straight to your card, even with weak signal at the gate.</p>
            </div>
          )}
        </>
      )}
    </div>
  );
}
