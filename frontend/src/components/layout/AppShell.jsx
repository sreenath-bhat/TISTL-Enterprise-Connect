import AlertBell from "@/components/layout/AlertBell";
import { useEffect, useState } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { UserButton } from "@clerk/react";
import { BarChart3, Boxes, Briefcase, Building2, CheckSquare, Database, FolderKanban, GitBranch, Headphones, Home, Inbox as InboxIcon, KeyRound, Landmark, LayoutGrid, Menu, Palette, Search, Settings, UserRound, Users, X } from "lucide-react";
import { applyTheme, logoUrl } from "@/lib/theme";
import { SignOutButton } from "@clerk/react";
import { CreditCard } from "lucide-react";
import { daysLeft } from "@/pages/Billing";
import { CommandDialog, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList } from "@/components/ui/command";
import { NAV, RESOURCES } from "@/config/resources";
import { useApi } from "@/lib/api";
import { label } from "@/lib/format";
import { ErrorNote, Loading } from "@/components/common/ui";

const ICONS = { crm: Briefcase, finance: Landmark, inventory: Boxes, projects: FolderKanban, support: Headphones, hr: UserRound, work: LayoutGrid, facilities: Building2 };
const titleCase = (t) => t.replace(/(^|[\s/(-])([a-z])/g, (m, p, c) => p + c.toUpperCase());
const SPECIAL = { inbox: ["/app/inbox", "My inbox"], compliance: ["/app/compliance", "Compliance calendar"], bank_rec: ["/app/finance/bank", "Bank reconciliation"], stock: ["/app/inventory/stock", "Stock summary"], my_hr: ["/app/hr/me", "My HR"], org_chart: ["/app/hr/org-chart", "Org chart"], form16: ["/app/hr/form16", "Form 16"], gst_returns: ["/app/compliance/gst", "GST return drafts"], my_visits: ["/app/field", "My field visits"], id_card_design: ["/app/hr/id-card-design", "ID card design"], route_map: ["/app/field/map", "Technician day map"], gate: ["/app/gate", "Gate desk"], reception: ["/app/reception", "Reception"], support_settings: ["/app/support/settings", "Support calendar"] };
export const pathFor = (entity, id) => (id ? `/app/${entity}/${id}` : `/app/${entity}`);

function useNav() {
  const { me } = useApi();
  if (!me) return [];
  return NAV.map((g) => ({
    ...g,
    items: g.items.filter((e) => (e === "inbox" ? true : e === "compliance" ? me.permissions.compliance_items?.read : e === "bank_rec" ? me.permissions.bank_lines?.read : e === "stock" ? me.permissions.items?.read && me.modules.includes("inventory")
      : e === "support_settings" ? ["admin", "support"].includes(me.user.role)
      : e === "gst_returns" ? me.modules.includes("finance") && ["admin", "finance"].includes(me.user.role)
      : e === "route_map" ? me.permissions.service_visits?.read && me.user.role !== "finance"
      : e === "gate" || e === "reception" ? me.modules.includes("facilities") && ["admin", "operations"].includes(me.user.role)
      : e === "my_visits" ? me.permissions.service_visits?.read && me.user.role !== "finance"
      : e === "id_card_design" ? me.modules.includes("hr") && ["admin", "hr"].includes(me.user.role)
      : e === "my_hr" ? me.employee && me.permissions.leave_requests?.read
      : e === "org_chart" ? me.permissions.departments?.read
      : e === "form16" ? me.permissions.payslips?.read && (me.employee || ["admin", "hr"].includes(me.user.role))
      : e === "employees" || e === "attendance" || e === "employee_documents" || e === "payslips" ? me.permissions[e]?.read && ["admin", "hr", "finance"].includes(me.user.role) && (e !== "employee_documents" || me.user.role !== "finance")
      : me.permissions[e]?.read)),
  })).filter((g) => g.items.length);
}

function NavItem({ to, icon: Icon, children, testid, badge, onClick }) {
  return (
    <NavLink to={to} end={to === "/app" || to === "/app/compliance"} onClick={onClick} data-testid={testid}
      className={({ isActive }) => `flex items-center gap-2.5 rounded-md px-2.5 py-1.5 text-[13px] transition-colors ${isActive ? "bg-yellow-500/15 text-yellow-300 font-semibold" : "text-slate-300 hover:bg-white/5 hover:text-white"}`}>
      {Icon && <Icon className="h-4 w-4 shrink-0" />}
      <span className="flex-1 truncate">{children}</span>
      {badge ? <span className="rounded-full bg-yellow-500 px-1.5 text-[11px] font-bold text-slate-900">{badge}</span> : null}
    </NavLink>
  );
}

function Sidebar({ onNavigate }) {
  const { me, approvals } = useApi();
  const groups = useNav();
  return (
    <div className="flex h-full flex-col bg-sidebar text-slate-200">
      <Link to="/app" onClick={onNavigate} className="flex items-center gap-2.5 px-4 py-4" data-testid="brand-link">
        <div className="grid h-8 w-8 shrink-0 place-items-center rounded-md bg-yellow-500 font-black text-slate-900">EC</div>
        <div className="min-w-0 leading-tight">
          <p className="text-sm font-bold text-white">Enterprise Connect</p>
          <p className="truncate text-[11px] text-slate-400">{me?.organization?.name?.split(" ").slice(0, 2).join(" ")}</p>
        </div>
        {me?.organization?.logo_file_id && (
          <img src={logoUrl(me.organization.logo_file_id)} alt={`${me.organization.name} logo`} data-testid="company-logo"
            className="h-8 w-8 shrink-0 rounded-md bg-white object-contain p-0.5" />
        )}
      </Link>
      <nav className="flex-1 space-y-5 overflow-y-auto px-3 pb-6 scroll-thin">
        <div className="space-y-0.5">
          <NavItem to="/app" icon={Home} testid="nav-dashboard" onClick={onNavigate}>Dashboard</NavItem>
          <NavItem to="/app/approvals" icon={CheckSquare} testid="nav-approvals" badge={approvals} onClick={onNavigate}>Approval Inbox</NavItem>
          <NavItem to="/app/reports" icon={BarChart3} testid="nav-reports" onClick={onNavigate}>Reports</NavItem>
        </div>
        {groups.map((g) => {
          const Icon = ICONS[g.module];
          return (
            <div key={g.group}>
              <p className="mb-1 flex items-center gap-2 px-2.5 text-[11px] font-semibold uppercase tracking-[0.16em] text-slate-500"><Icon className="h-3.5 w-3.5" />{g.group}</p>
              <div className="space-y-0.5">
                {g.items.map((e) => (
                  <NavItem key={e} to={SPECIAL[e]?.[0] || pathFor(e)} testid={`nav-${e}`} onClick={onNavigate}>
                    {titleCase(SPECIAL[e]?.[1] || RESOURCES[e].title)}
                  </NavItem>
                ))}
              </div>
            </div>
          );
        })}
        {me?.user.is_super && (
          <div>
            <p className="mb-1 px-2.5 text-[11px] font-semibold uppercase tracking-[0.16em] text-slate-500">Platform</p>
            <NavItem to="/app/platform" icon={Building2} testid="nav-platform" onClick={onNavigate}>Tenants & Plans</NavItem>
          </div>
        )}
        {me?.user.role === "admin" && (
          <div>
            <p className="mb-1 px-2.5 text-[11px] font-semibold uppercase tracking-[0.16em] text-slate-500">Administration</p>
            <NavItem to="/app/admin/users" icon={Users} testid="nav-users" onClick={onNavigate}>Users & Roles</NavItem>
            <NavItem to="/app/admin/settings" icon={Settings} testid="nav-settings" onClick={onNavigate}>Organization</NavItem>
            <NavItem to="/app/admin/branding" icon={Palette} testid="nav-branding" onClick={onNavigate}>Branding</NavItem>
            <NavItem to="/app/admin/sso" icon={KeyRound} testid="nav-sso" onClick={onNavigate}>Single Sign-On</NavItem>
            <NavItem to="/app/approval_rules" icon={GitBranch} testid="nav-approval-rules" onClick={onNavigate}>Approval Rules</NavItem>
            <NavItem to="/app/admin/master-data" icon={Database} testid="nav-master-data" onClick={onNavigate}>Master Data</NavItem>
            <NavItem to="/app/billing" icon={CreditCard} testid="nav-billing" onClick={onNavigate}>Billing & Plan</NavItem>
          </div>
        )}
      </nav>
    </div>
  );
}

function GlobalSearch({ open, setOpen }) {
  const { api } = useApi();
  const nav = useNavigate();
  const [q, setQ] = useState("");
  const [res, setRes] = useState([]);
  useEffect(() => {
    if (q.length < 2) return setRes([]);
    const t = setTimeout(() => api.get(`/search?q=${encodeURIComponent(q)}`).then((r) => setRes(r.data)).catch(() => {}), 220);
    return () => clearTimeout(t);
  }, [q, api]);
  return (
    <CommandDialog open={open} onOpenChange={setOpen}>
      <CommandInput data-testid="global-search-input" placeholder="Search leads, deals, invoices, tickets…" value={q} onValueChange={setQ} />
      <CommandList>
        <CommandEmpty>{q.length < 2 ? "Type at least 2 characters" : "No matches"}</CommandEmpty>
        {res.length > 0 && (
          <CommandGroup heading="Results">
            {res.map((r) => (
              <CommandItem key={r.id} value={`${r.title} ${r.subtitle} ${r.id}`} data-testid={`search-result-${r.entity}`}
                onSelect={() => { setOpen(false); nav(pathFor(r.entity, r.id)); }}>
                <div>
                  <p className="text-sm font-medium">{r.title}</p>
                  <p className="text-xs text-slate-500">{label(r.entity)} · {r.subtitle}</p>
                </div>
              </CommandItem>
            ))}
          </CommandGroup>
        )}
      </CommandList>
    </CommandDialog>
  );
}

const BOTTOM = [
  { to: "/app", icon: Home, label: "Home", testid: "bottom-nav-dashboard" },
  { to: "/app/inbox", icon: InboxIcon, label: "Inbox", testid: "bottom-nav-inbox" },
  { to: "/app/reports", icon: BarChart3, label: "Reports", testid: "bottom-nav-reports" },
];

export default function AppShell() {
  const { me, meError } = useApi();
  const [drawer, setDrawer] = useState(false);
  const [search, setSearch] = useState(false);
  const loc = useLocation();
  useEffect(() => { applyTheme({ primary: me?.organization?.theme_primary, sidebar: me?.organization?.theme_sidebar }); }, [me?.organization?.theme_primary, me?.organization?.theme_sidebar]);
  useEffect(() => {
    const h = (e) => { if ((e.metaKey || e.ctrlKey) && e.key === "k") { e.preventDefault(); setSearch((s) => !s); } };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, []);
  if (meError)
    return (
      <div className="mx-auto max-w-lg space-y-4 p-8" data-testid="no-access-screen">
        <ErrorNote text={meError.replace("NO_TENANT: ", "")} />
        <SignOutButton><button className="rounded-md bg-yellow-400 px-4 py-2 text-sm font-semibold text-slate-900" data-testid="no-access-sign-out">Sign out</button></SignOutButton>
      </div>
    );
  if (!me) return <Loading text="Loading your workspace" />;
  return (
    <div className="min-h-screen bg-slate-50">
      <aside className="no-print fixed inset-y-0 left-0 z-40 hidden w-64 lg:block"><Sidebar /></aside>
      {drawer && (
        <div className="fixed inset-0 z-50 lg:hidden" data-testid="mobile-drawer">
          <div className="absolute inset-0 bg-slate-950/60 backdrop-blur-sm" onClick={() => setDrawer(false)} />
          <div className="absolute inset-y-0 left-0 w-72 fade-up">
            <button className="absolute right-3 top-4 z-10 text-slate-400" onClick={() => setDrawer(false)} data-testid="mobile-drawer-close"><X className="h-5 w-5" /></button>
            <Sidebar onNavigate={() => setDrawer(false)} />
          </div>
        </div>
      )}
      <div className="lg:pl-64">
        <header className="no-print sticky top-0 z-30 flex h-14 items-center justify-between gap-3 border-b border-slate-200 bg-white/90 px-4 backdrop-blur-md sm:px-6">
          <div className="flex items-center gap-2">
            <button className="lg:hidden" onClick={() => setDrawer(true)} data-testid="mobile-menu-button"><Menu className="h-5 w-5" /></button>
            <button onClick={() => setSearch(true)} data-testid="global-search-button"
              className="flex items-center gap-2 rounded-md border border-slate-200 bg-slate-50 px-3 py-1.5 text-sm text-slate-500 transition-colors hover:border-yellow-400 sm:w-80">
              <Search className="h-4 w-4" /><span className="hidden sm:inline">Search everything</span>
              <kbd className="ml-auto hidden rounded border bg-white px-1.5 text-[10px] sm:inline">Ctrl K</kbd>
            </button>
          </div>
          <div className="flex items-center gap-3">
            <AlertBell />
            <div className="hidden text-right sm:block">
              <p className="text-sm font-semibold text-slate-800" data-testid="header-user-name">{me.user.name}</p>
              <p className="text-[11px] uppercase tracking-wider text-yellow-700" data-testid="header-user-role">{me.user.role}</p>
            </div>
            <UserButton />
          </div>
        </header>
        {!me.user.read_only && daysLeft(me.organization?.subscription?.expiry_date) !== null && daysLeft(me.organization?.subscription?.expiry_date) <= 7 && (
          <div className="no-print bg-yellow-400 px-4 py-2 text-center text-sm font-semibold text-slate-900" data-testid="subscription-countdown-banner">
            {daysLeft(me.organization.subscription.expiry_date)} day{daysLeft(me.organization.subscription.expiry_date) === 1 ? "" : "s"} left on your {me.organization.subscription.plan_name} plan (expires {me.organization.subscription.expiry_date}).
            {me.user.role === "admin" && <Link to="/app/billing" className="ml-2 underline" data-testid="countdown-renew-link">Renew now</Link>}
          </div>
        )}
        {me.user.read_only && (
          <div className="no-print bg-red-600 px-4 py-2 text-center text-sm font-medium text-white" data-testid="subscription-expired-banner">
            Your {me.organization?.subscription?.plan_name} subscription expired on {me.organization?.subscription?.expiry_date}. The workspace is read-only until it is renewed.
            {me.user.role === "admin" && <Link to="/app/billing" className="ml-2 underline" data-testid="expired-renew-link">Renew now</Link>}
          </div>
        )}
        <main key={loc.pathname} className={`mx-auto min-w-0 overflow-x-hidden ${loc.pathname === "/app/deals/board" ? "max-w-none" : "max-w-7xl"} space-y-6 p-4 pb-24 sm:p-6 lg:p-8 lg:pb-8`}><Outlet /></main>
      </div>
      <nav className="no-print fixed inset-x-0 bottom-0 z-30 grid grid-cols-4 border-t border-slate-200 bg-white lg:hidden">
        {BOTTOM.map((b) => (
          <NavLink key={b.to} to={b.to} end data-testid={b.testid} className={({ isActive }) => `flex flex-col items-center gap-0.5 py-2 text-[11px] ${isActive ? "text-yellow-700" : "text-slate-500"}`}>
            <b.icon className="h-5 w-5" />{b.label}
          </NavLink>
        ))}
        <button onClick={() => setDrawer(true)} data-testid="bottom-nav-more" className="flex flex-col items-center gap-0.5 py-2 text-[11px] text-slate-500"><Menu className="h-5 w-5" />Modules</button>
      </nav>
      <GlobalSearch open={search} setOpen={setSearch} />
    </div>
  );
}
