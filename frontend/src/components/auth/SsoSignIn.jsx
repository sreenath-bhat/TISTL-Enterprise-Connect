import { useState } from "react";
import { useSignIn } from "@clerk/react";
import { KeyRound, Loader2 } from "lucide-react";
import axios from "axios";
import { logoUrl } from "@/lib/theme";

const API = `${process.env.REACT_APP_BACKEND_URL}/api`;
const ERRORS = { not_configured: "Single sign-on is not set up for this company yet.", provider_unreachable: "Your identity provider could not be reached. Try again shortly.",
  expired: "The sign-in took too long. Please start again.", denied: "Sign-in was cancelled at your identity provider.", verification_failed: "We could not verify the sign-in from your identity provider.",
  domain_mismatch: "That account's email is not on your company's SSO domains.", account_error: "We could not open your account. Try again.",
  other_organisation: "This email already belongs to another organisation.", revoked: "Your access has been revoked.", not_invited: "Ask your administrator to invite you first.",
  seat_limit: "Your organisation has reached its user limit." };
const NAMES = { saml: "SAML (ADFS)", google: "Google Workspace", microsoft: "Microsoft Entra ID", okta: "Okta" };

export default function SsoSignIn() {
  const { signIn } = useSignIn();
  const [open, setOpen] = useState(false);
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  const err = new URLSearchParams(window.location.search).get("sso_error");
  const [note, setNote] = useState(err ? { tone: "warn", text: ERRORS[err] || "Company sign-in did not complete. Try again." } : null);

  const go = async (e) => {
    e.preventDefault();
    setBusy(true);
    setNote(null);
    try {
      const { data } = await axios.post(`${API}/public/sso/discover`, { email });
      if (!data.found) return setNote({ tone: "warn", text: "Your company has not enabled single sign-on. Sign in with your email and password below." });
      if (data.provider !== "google" && data.status === "live") {
        setNote({ tone: "ok", org: data, text: `Redirecting to ${NAMES[data.provider]} for ${data.organization}…` });
        window.location.assign(`${API}/sso/${data.provider === "saml" ? "saml" : "oidc"}/start?email=${encodeURIComponent(email)}`);
        return;
      }
      if (data.provider !== "google" || data.status !== "live")
        return setNote({ tone: "warn", org: data, text: `${data.organization} uses ${NAMES[data.provider]} SSO, which your administrator is still setting up. Sign in with email and password for now.` });
      setNote({ tone: "ok", org: data, text: `Redirecting to ${NAMES.google} for ${data.organization}…` });
      const res = await signIn.sso({ strategy: "oauth_google", redirectUrl: `${window.location.origin}/app`, redirectCallbackUrl: `${window.location.origin}/sso-callback` });
      if (res?.error) throw res.error;
    } catch (err) {
      setNote({ tone: "warn", text: err?.response?.data?.detail || err?.message || "Could not start single sign-on" });
    } finally {
      setBusy(false);
    }
  };

  if (!open && !err)
    return (
      <button onClick={() => setOpen(true)} data-testid="sso-open-button"
        className="flex w-full max-w-[400px] items-center justify-center gap-2 rounded-lg border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-800 shadow-sm transition-colors hover:border-yellow-500 hover:bg-yellow-50">
        <KeyRound className="h-4 w-4" />Sign in with company SSO
      </button>
    );
  return (
    <form onSubmit={go} className="w-full max-w-[400px] space-y-3 rounded-xl border border-slate-200 bg-white p-5 shadow-sm" data-testid="sso-form">
      <div className="flex items-center justify-between">
        <p className="text-sm font-semibold text-slate-900">Company single sign-on</p>
        <button type="button" className="text-xs text-slate-500 hover:text-slate-800" onClick={() => setOpen(false)} data-testid="sso-cancel-button">Cancel</button>
      </div>
      <input type="email" required autoFocus value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@yourcompany.com" data-testid="sso-email-input"
        className="w-full rounded-md border border-slate-200 px-3 py-2 text-sm outline-none focus:border-yellow-500 focus:ring-2 focus:ring-yellow-100" />
      <button type="submit" disabled={busy} data-testid="sso-continue-button"
        className="flex w-full items-center justify-center gap-2 rounded-md bg-yellow-400 px-4 py-2 text-sm font-semibold text-slate-900 hover:bg-yellow-300 disabled:opacity-60">
        {busy && <Loader2 className="h-4 w-4 animate-spin" />}Continue with SSO
      </button>
      {note && (
        <div className={`flex items-start gap-2 rounded-md p-2.5 text-xs ${note.tone === "ok" ? "bg-emerald-50 text-emerald-800" : "bg-yellow-50 text-yellow-900"}`} data-testid="sso-message">
          {note.org?.logo_file_id && <img src={logoUrl(note.org.logo_file_id)} alt="" className="h-6 w-6 rounded object-contain" />}
          <span>{note.text}</span>
        </div>
      )}
    </form>
  );
}
