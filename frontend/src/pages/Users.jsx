import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { ErrorNote, Loading, PageHeader, Panel, StatusBadge } from "@/components/common/ui";
import { errMsg, useApi, useFetch } from "@/lib/api";
import { fdatetime, label } from "@/lib/format";

const ROLE_HELP = {
  admin: "Everything, incl. users & settings", finance: "Accounting, GST, invoices, inventory view", sales: "Leads, deals, quotes",
  operations: "Inventory, projects, time approval", support: "Tickets & knowledge base", member: "Own timesheets & tickets",
};

export default function Users() {
  const { api, me } = useApi();
  const { data, error, loading, reload } = useFetch("/users");
  if (error) return <ErrorNote text={error} />;
  if (loading && !data) return <Loading />;
  const setRole = async (u, role) => {
    if (!window.confirm(`Change ${u.name}'s role to ${role}?`)) return;
    try { await api.patch(`/users/${u.user_id}/role`, { role }); toast.success(`${u.name} is now ${role}`); reload(); } catch (e) { toast.error(errMsg(e)); }
  };
  const status = async (u, action) => {
    try { await api.post(`/users/${u.user_id}/${action}`); toast.success(action === "revoke" ? "Access revoked" : "Access restored"); reload(); } catch (e) { toast.error(errMsg(e)); }
  };
  return (
    <>
      <PageHeader eyebrow="Administration" title="Users & roles" subtitle="New people join by signing up; they start as Member until you assign a role. Revoked users are blocked on their next request." />
      <div className="hidden gap-3 sm:grid sm:grid-cols-2 lg:grid-cols-3">
        {data.roles.map((r) => <div key={r} className="rounded-lg border border-slate-200 bg-white p-3 text-sm"><p className="font-semibold capitalize text-slate-900">{r}</p><p className="text-xs text-slate-500">{ROLE_HELP[r]}</p></div>)}
      </div>
      <Panel>
        <div className="overflow-x-auto scroll-thin">
          <table className="w-full min-w-[720px] text-sm" data-testid="users-table">
            <thead><tr className="bg-slate-50 text-left text-xs font-semibold uppercase tracking-wider text-slate-500"><th className="px-4 py-2.5">User</th><th className="px-4">Role</th><th className="px-4">Status</th><th className="px-4">Last login</th><th /></tr></thead>
            <tbody>
              {data.users.map((u) => (
                <tr key={u.user_id} className="border-b border-slate-100" data-testid={`user-row-${u.email}`}>
                  <td className="px-4 py-3"><p className="font-medium text-slate-900">{u.name}</p><p className="text-xs text-slate-500">{u.email}</p></td>
                  <td className="px-4">
                    <select data-testid={`user-role-select-${u.email}`} value={u.role} disabled={u.user_id === me.user.user_id} title={u.user_id === me.user.user_id ? "You can't change your own role" : undefined} onChange={(e) => setRole(u, e.target.value)} className="rounded border border-slate-200 bg-white px-2 py-1 text-sm">
                      {data.roles.map((r) => <option key={r} value={r}>{label(r)}</option>)}
                    </select>
                  </td>
                  <td className="px-4"><StatusBadge value={u.status || "active"} /></td>
                  <td className="px-4 text-xs text-slate-500">{fdatetime(u.last_login)}</td>
                  <td className="px-4 text-right">
                    {u.user_id !== me.user.user_id && (u.status === "revoked"
                      ? <Button size="sm" variant="outline" onClick={() => status(u, "restore")} data-testid={`user-restore-${u.email}`}>Restore</Button>
                      : <Button size="sm" variant="outline" className="text-red-700" onClick={() => status(u, "revoke")} data-testid={`user-revoke-${u.email}`}>Revoke</Button>)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Panel>
    </>
  );
}
