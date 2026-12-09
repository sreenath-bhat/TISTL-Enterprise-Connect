import { Link } from "react-router-dom";
import { ArrowRight, Boxes, Briefcase, FolderKanban, Headphones, Landmark, ShieldCheck } from "lucide-react";

const MODULES = [
  { icon: Briefcase, t: "CRM & quotations", d: "Leads to GST quotes with discount approvals" },
  { icon: Landmark, t: "Finance & GST", d: "Double-entry ledger, CGST/SGST/IGST, aging" },
  { icon: Boxes, t: "Inventory", d: "Multi-warehouse stock, POs, goods receipt" },
  { icon: FolderKanban, t: "Projects & time", d: "Task boards, timesheets, billing from time" },
  { icon: Headphones, t: "Service desk", d: "Tickets with SLA timers and knowledge base" },
  { icon: ShieldCheck, t: "Controls", d: "Roles, approvals, audit trail on every record" },
];
const IMG = "https://images.unsplash.com/photo-1621831337128-35676ca30868?crop=entropy&cs=srgb&fm=jpg&q=80&w=1400";

export default function Landing() {
  return (
    <div className="min-h-screen bg-[#0B1220] text-white">
      <div className="mx-auto grid min-h-screen max-w-7xl gap-10 px-5 py-8 sm:px-8 lg:grid-cols-[1.1fr_0.9fr] lg:items-center lg:py-0">
        <div className="space-y-10 fade-up">
          <div className="flex items-center gap-2.5">
            <div className="grid h-9 w-9 place-items-center rounded-md bg-yellow-500 font-black text-slate-900">EC</div>
            <span className="text-sm font-semibold tracking-wide text-slate-300">Tricube InnoSoft Technologies</span>
          </div>
          <div className="space-y-5">
            <p className="text-xs font-semibold uppercase tracking-[0.24em] text-yellow-400">Unified business platform</p>
            <h1 className="text-4xl font-extrabold leading-[1.05] tracking-tight sm:text-5xl lg:text-6xl">Enterprise Connect.<br /><span className="text-slate-400">One record. Lead to ledger.</span></h1>
            <p className="max-w-xl text-base leading-relaxed text-slate-400">Sales, GST accounting, inventory, projects and service desk on a single, permissioned data model — built India-first for growing companies.</p>
          </div>
          <div className="flex flex-wrap gap-3">
            <Link to="/sign-in" data-testid="landing-sign-in-button" className="inline-flex items-center gap-2 rounded-md bg-yellow-500 px-5 py-3 text-sm font-bold text-slate-900 transition-colors hover:bg-yellow-400">
              Sign in <ArrowRight className="h-4 w-4" />
            </Link>
            <Link to="/sign-up" data-testid="landing-sign-up-button" className="inline-flex items-center rounded-md border border-slate-700 px-5 py-3 text-sm font-semibold text-slate-200 transition-colors hover:border-slate-400">Create account</Link>
          </div>
          <div className="grid gap-px overflow-hidden rounded-xl border border-slate-800 bg-slate-800 sm:grid-cols-2 lg:grid-cols-3">
            {MODULES.map((m) => (
              <div key={m.t} className="bg-[#0B1220] p-4">
                <m.icon className="h-5 w-5 text-yellow-400" />
                <p className="mt-3 text-sm font-semibold">{m.t}</p>
                <p className="mt-1 text-xs text-slate-500">{m.d}</p>
              </div>
            ))}
          </div>
        </div>
        <div className="relative hidden h-[78vh] overflow-hidden rounded-2xl lg:block">
          <img src={IMG} alt="Corporate office" className="h-full w-full object-cover opacity-80" />
          <div className="absolute inset-0 bg-gradient-to-t from-[#0B1220] via-transparent to-transparent" />
          <div className="absolute bottom-6 left-6 right-6 rounded-xl border border-white/10 bg-white/10 p-5 backdrop-blur-xl">
            <p className="text-xs uppercase tracking-widest text-yellow-300">Today at a glance</p>
            <div className="mt-3 grid grid-cols-3 gap-4 font-num">
              <div><p className="text-2xl font-bold">₹1.1 Cr</p><p className="text-[11px] text-slate-300">Open pipeline</p></div>
              <div><p className="text-2xl font-bold">98%</p><p className="text-[11px] text-slate-300">SLA met</p></div>
              <div><p className="text-2xl font-bold">2</p><p className="text-[11px] text-slate-300">Approvals</p></div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
