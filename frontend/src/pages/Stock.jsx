import { useState } from "react";
import { SlidersHorizontal } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import DataTable from "@/components/common/DataTable";
import FormDialog from "@/components/common/FormDialog";
import { ErrorNote, PageHeader, Panel, Stat } from "@/components/common/ui";
import { useApi, useFetch } from "@/lib/api";
import { compactInr } from "@/lib/format";

const COLS = [{ key: "sku", label: "SKU", mono: true }, { key: "item" }, { key: "warehouse" }, { key: "on_hand", label: "On hand", type: "num" },
  { key: "reserved", type: "num" }, { key: "available", type: "num" }, { key: "reorder_level", label: "Reorder at", type: "num" }, { key: "value", type: "inr" }, { key: "low", label: "Alert", type: "flag" }];

export default function Stock() {
  const { api, me } = useApi();
  const { data, error, loading, reload } = useFetch("/inventory/stock");
  const [open, setOpen] = useState(false);
  if (error) return <ErrorNote text={error} />;
  const rows = (data || []).map((r) => ({ ...r, id: `${r.item_id}-${r.warehouse_id}`, low: r.available <= r.reorder_level ? "Reorder" : null }));
  const canAdjust = ["admin", "operations"].includes(me.user.role);
  return (
    <>
      <PageHeader eyebrow="Inventory" title="Stock summary" subtitle="Available = on hand − reserved for confirmed sales orders.">
        {canAdjust && <Button onClick={() => setOpen(true)} variant="outline" data-testid="stock-adjust-button"><SlidersHorizontal className="mr-1.5 h-4 w-4" />Stock adjustment</Button>}
      </PageHeader>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Stock value" value={compactInr(rows.reduce((a, r) => a + r.value, 0))} testid="stock-total-value" />
        <Stat label="SKU × locations" value={rows.length} testid="stock-locations" />
        <Stat label="Units on hand" value={rows.reduce((a, r) => a + r.on_hand, 0)} testid="stock-units" />
        <Stat label="Reorder alerts" value={rows.filter((r) => r.low).length} testid="stock-alerts" accent />
      </div>
      <Panel><DataTable columns={COLS} rows={rows} loading={loading} testid="stock-table" /></Panel>
      <FormDialog open={open} onOpenChange={setOpen} title="Stock adjustment" testid="stock-adjust"
        fields={[{ key: "item_id", type: "ref", entity: "items", label: "Item", required: true }, { key: "warehouse_id", type: "ref", entity: "warehouses", label: "Warehouse", required: true },
          { key: "qty", type: "number", required: true, label: "Quantity (+ add / − remove)" }, { key: "reason", required: true, label: "Reason (cycle count, damage…)" }]}
        onSubmit={async (f) => { await api.post("/inventory/adjust", f); toast.success("Stock adjusted"); reload(); }} />
    </>
  );
}
