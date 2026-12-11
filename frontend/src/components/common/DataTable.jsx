import { ArrowDown, ArrowUp, ArrowUpDown } from "lucide-react";
import { Cell, isRight, Loading } from "@/components/common/ui";

export default function DataTable({ columns, rows, onRowClick, loading, empty = "No records yet", testid = "data-table", sort, onSort }) {
  if (loading && !rows) return <Loading />;
  if (!rows?.length) return <p data-testid={`${testid}-empty`} className="p-8 text-center text-sm text-slate-500">{empty}</p>;
  return (
    <div className="overflow-x-auto scroll-thin" data-testid={testid}>
      <table className="w-full min-w-[640px] text-sm">
        <thead>
          <tr>
            {columns.map((c) => (
              <th key={c.key} className={`sticky top-0 border-b bg-slate-50 px-3 py-2.5 text-xs font-semibold uppercase tracking-wider text-slate-500 sm:px-4 ${isRight(c) ? "text-right" : "text-left"}`}>
                {onSort ? (
                  <button type="button" onClick={() => onSort(sort === c.key ? `-${c.key}` : c.key)} data-testid={`${testid}-sort-${c.key}`}
                    className={`inline-flex items-center gap-1 uppercase tracking-wider hover:text-slate-900 ${sort?.replace("-", "") === c.key ? "text-slate-900" : ""}`}>
                    {c.label || c.key.replace(/_/g, " ")}
                    {sort === c.key ? <ArrowUp className="h-3 w-3" /> : sort === `-${c.key}` ? <ArrowDown className="h-3 w-3" /> : <ArrowUpDown className="h-3 w-3 opacity-30" />}
                  </button>
                ) : (c.label || c.key.replace(/_/g, " "))}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={r.id || i} data-testid={`${testid}-row-${i}`} onClick={() => onRowClick?.(r)}
              className={`border-b border-slate-100 transition-colors hover:bg-yellow-50/40 ${onRowClick ? "cursor-pointer" : ""}`}>
              {columns.map((c) => (
                <td key={c.key} className={`px-3 py-2.5 sm:px-4 sm:py-3 text-slate-700 ${isRight(c) ? "text-right" : ""}`}><Cell col={c} row={r} /></td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
