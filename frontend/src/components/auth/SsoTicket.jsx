import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useSignIn } from "@clerk/react";

export default function SsoTicket() {
  const { signIn } = useSignIn();
  const nav = useNavigate();
  const [msg, setMsg] = useState("Completing company sign-in…");
  const started = useRef(false);
  useEffect(() => {
    if (!signIn || started.current) return;
    started.current = true;
    const ticket = new URLSearchParams(window.location.hash.slice(1)).get("ticket");
    window.history.replaceState(null, "", "/sso-ticket");
    if (!ticket) { setMsg("This sign-in link is missing or has expired."); return; }
    (async () => {
      const r = await signIn.ticket({ ticket });
      if (r?.error) { setMsg(r.error.message || "Sign-in failed. Try again from the login page."); return; }
      const f = await signIn.finalize({ navigate: () => nav("/app", { replace: true }) });
      if (f?.error) setMsg(f.error.message || "Sign-in failed. Try again from the login page.");
    })();
  }, [signIn, nav]);
  return <p className="text-sm text-slate-600" data-testid="sso-ticket-message">{msg}</p>;
}
