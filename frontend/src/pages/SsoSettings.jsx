import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { ErrorNote, Loading, PageHeader, Panel, StatusBadge } from "@/components/common/ui";
import { inputCls } from "@/components/common/FormDialog";
import { errMsg, useApi } from "@/lib/api";

const PROVIDERS = { google: "Google Workspace", microsoft: "Microsoft Entra ID (Azure AD)", okta: "Okta", saml: "SAML 2.0 (ADFS and other identity systems)" };
const ROLES = ["member", "sales", "operations", "support", "finance", "hr"];

function F({ label, children }) {
  return <label className="block space-y-1.5"><span className="text-xs font-medium text-slate-600">{label}</span>{children}</label>;
}

export default function SsoSettings() {
  const { api } = useApi();
  const [form, setForm] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { api.get("/sso").then((r) => setForm({ ...r.data, domains: (r.data.domains || []).join(", ") })).catch((e) => setError(errMsg(e))); }, []);
  if (error) return <ErrorNote text={error} />;
  if (!form) return <Loading />;
  const set = (k) => (e) => setForm((s) => ({ ...s, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value }));
  const save = async (e) => {
    e.preventDefault();
    setBusy(true);
    try { const r = await api.put("/sso", form); setForm((s) => ({ ...r.data, redirect_uri: s.redirect_uri, saml_sp: s.saml_sp, client_secret: "", idp_cert: "", domains: r.data.domains.join(", ") })); toast.success("Single sign-on saved"); }
    catch (err) { toast.error(errMsg(err)); } finally { setBusy(false); }
  };
  const external = form.provider === "microsoft" || form.provider === "okta";
  const saml = form.provider === "saml";
  return (
    <>
      <PageHeader eyebrow="Administration" title="Single sign-on" subtitle="Let people with your company email sign in through your identity provider, using “Sign in with company SSO” on the login page.">
        {form.status && <StatusBadge value={form.enabled ? form.status : "disabled"} testid="sso-status" />}
      </PageHeader>
      <form onSubmit={save} className="grid gap-6 lg:grid-cols-2">
        <Panel title="Connection" testid="sso-connection-panel">
          <div className="space-y-4 p-5">
            <label className="flex items-center gap-2 text-sm font-medium text-slate-800">
              <input type="checkbox" className="h-4 w-4 accent-yellow-600" checked={!!form.enabled} onChange={set("enabled")} data-testid="sso-enabled-checkbox" />Enable SSO for my company
            </label>
            <F label="Identity provider">
              <select className={inputCls} value={form.provider} onChange={set("provider")} data-testid="sso-provider-select">
                {Object.entries(PROVIDERS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </select>
            </F>
            <F label="Company email domains (comma separated)">
              <input className={inputCls} value={form.domains} onChange={set("domains")} placeholder="tistl.in, tistl.com" data-testid="sso-domains-input" />
            </F>
            {saml && (
              <div className="space-y-4 rounded-lg border border-yellow-200 bg-yellow-50 p-4" data-testid="sso-saml-fields">
                <ol className="list-decimal space-y-1 pl-4 text-xs text-yellow-900">
                  <li>In ADFS Management › Relying Party Trusts › Add (claims aware), import our metadata URL or enter the values below.</li>
                  <li>Identifier (entity ID): <code className="break-all rounded bg-white px-1 font-num" data-testid="saml-sp-entity">{form.saml_sp?.entity_id}</code></li>
                  <li>SAML 2.0 Web SSO (assertion consumer) URL: <code className="break-all rounded bg-white px-1 font-num" data-testid="saml-sp-acs">{form.saml_sp?.acs_url}</code></li>
                  <li>Add a claim rule sending E-Mail-Addresses (and Name). Sign the assertion with SHA-256; do not encrypt it.</li>
                </ol>
                <F label="IdP sign-on URL (e.g. https://adfs.yourcompany.com/adfs/ls/)"><input className={inputCls} value={form.idp_sso_url || ""} onChange={set("idp_sso_url")} data-testid="sso-idp-url-input" /></F>
                <F label="IdP entity ID / identifier (e.g. http://adfs.yourcompany.com/adfs/services/trust)"><input className={inputCls} value={form.idp_entity_id || ""} onChange={set("idp_entity_id")} data-testid="sso-idp-entity-input" /></F>
                <F label={form.has_idp_cert ? "Token-signing certificate (saved — paste a new one to replace)" : "Token-signing certificate (Base64 / PEM)"}>
                  <textarea rows={4} className={`${inputCls} font-num text-xs`} value={form.idp_cert || ""} onChange={set("idp_cert")} placeholder="-----BEGIN CERTIFICATE-----" data-testid="sso-idp-cert-input" /></F>
              </div>
            )}
            {external && (
              <div className="space-y-4 rounded-lg border border-yellow-200 bg-yellow-50 p-4" data-testid="sso-external-fields">
                <ol className="list-decimal space-y-1 pl-4 text-xs text-yellow-900">
                  <li>{form.provider === "microsoft" ? "In Microsoft Entra admin centre › App registrations › New registration (Web)." : "In Okta Admin › Applications › Create App Integration › OIDC › Web Application."}</li>
                  <li>Set the redirect URI to: <code className="break-all rounded bg-white px-1 font-num" data-testid="sso-redirect-uri">{form.redirect_uri}</code></li>
                  <li>Create a client secret and allow the openid, email and profile scopes, then paste the values below.</li>
                </ol>
                <F label={form.provider === "microsoft" ? "Issuer URL (https://login.microsoftonline.com/<tenant-id>/v2.0)" : "Issuer URL (https://<your-org>.okta.com)"}>
                  <input className={inputCls} value={form.issuer_url || ""} onChange={set("issuer_url")} data-testid="sso-issuer-input" /></F>
                <F label="Client ID"><input className={inputCls} value={form.client_id || ""} onChange={set("client_id")} data-testid="sso-client-id-input" /></F>
                <F label={form.has_client_secret ? "Client secret (saved — leave blank to keep)" : "Client secret"}>
                  <input type="password" autoComplete="new-password" className={inputCls} value={form.client_secret || ""} onChange={set("client_secret")} data-testid="sso-client-secret-input" /></F>
              </div>
            )}
          </div>
        </Panel>
        <Panel title="New users" testid="sso-provisioning-panel">
          <div className="space-y-4 p-5">
            <label className="flex items-start gap-2 text-sm text-slate-800">
              <input type="checkbox" className="mt-0.5 h-4 w-4 accent-yellow-600" checked={!!form.auto_provision} onChange={set("auto_provision")} data-testid="sso-autoprovision-checkbox" />
              <span>Automatically add colleagues who sign in with a company email (no invitation needed, within your plan's user limit)</span>
            </label>
            <F label="Role for new users">
              <select className={inputCls} value={form.default_role} onChange={set("default_role")} data-testid="sso-default-role-select">
                {ROLES.map((r) => <option key={r} value={r}>{r}</option>)}
              </select>
            </F>
            <p className="text-xs text-slate-500">Invited users keep the role on their invitation. You can change anyone's role later in Users & roles.</p>
            <Button type="submit" disabled={busy} className="bg-yellow-400 text-slate-900 hover:bg-yellow-300" data-testid="sso-save-button">{busy ? "Saving…" : "Save SSO settings"}</Button>
          </div>
        </Panel>
      </form>
    </>
  );
}
