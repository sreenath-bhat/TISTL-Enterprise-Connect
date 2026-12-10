import { useState } from "react";
import ResourceList from "@/pages/ResourceList";
import { PageHeader } from "@/components/common/ui";

const TABS = [["cost_centres", "Cost centres"], ["locations", "Branches & locations"], ["units", "Units of measure"], ["tax_codes", "Tax codes"]];

export default function MasterData() {
  const [tab, setTab] = useState(TABS[0][0]);
  return (
    <>
      <PageHeader eyebrow="Administration" title="Master data" subtitle="Shared reference data used across modules. Codes and names must be unique." />
      <div className="flex flex-wrap gap-2" data-testid="master-data-tabs">
        {TABS.map(([k, l]) => (
          <button key={k} onClick={() => setTab(k)} data-testid={`master-tab-${k}`}
            className={`rounded-full px-4 py-1.5 text-sm font-medium transition-colors ${tab === k ? "bg-yellow-400 text-slate-900" : "bg-white text-slate-600 ring-1 ring-slate-200 hover:bg-yellow-50"}`}>{l}</button>
        ))}
      </div>
      <ResourceList key={tab} entityOverride={tab} />
    </>
  );
}
