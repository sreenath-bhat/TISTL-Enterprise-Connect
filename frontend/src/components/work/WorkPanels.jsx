import { useState } from "react";
import { toast } from "sonner";
import { Camera, CheckCircle2, FileUp, MessageSquare, Plus, Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import DataTable from "@/components/common/DataTable";
import { Panel } from "@/components/common/ui";
import { inputCls } from "@/components/common/FormDialog";
import { errMsg, useApi, useFetch } from "@/lib/api";
import { openFile, uploadFile } from "@/lib/files";
import { fdatetime } from "@/lib/format";

export function TaskPanel({ rec, reload }) {
  const { api, me } = useApi();
  const [text, setText] = useState("");
  const [item, setItem] = useState("");
  const can = me.permissions.tasks?.write && !me.user.read_only;
  const run = async (fn, msg) => { try { await fn(); if (msg) toast.success(msg); reload(); } catch (e) { toast.error(errMsg(e)); } };
  const patchList = (list) => run(() => api.patch(`/v1/tasks/${rec.id}`, { checklist: list, version: rec.version }));
  const list = rec.checklist || [];
  const { data: deps } = useFetch(rec.depends_on?.length ? `/v1/tasks?limit=50` : null, [rec.id]);
  const { data: subs } = useFetch(`/v1/tasks?parent_id=${rec.id}&limit=50`, [rec.id, rec.version]);
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <Panel title={`Checklist (${list.filter((c) => c.done).length}/${list.length})`} testid="task-checklist-panel">
        <ul className="divide-y divide-slate-100">
          {list.map((c, i) => (
            <li key={i} className="flex items-center gap-2 px-4 py-2 text-sm">
              <input type="checkbox" className="h-4 w-4 accent-yellow-600" checked={c.done} disabled={!can} data-testid={`checklist-item-${i}`}
                onChange={() => patchList(list.map((x, j) => (j === i ? { ...x, done: !x.done } : x)))} />
              <span className={`flex-1 ${c.done ? "text-slate-400 line-through" : "text-slate-800"}`}>{c.text}</span>
              {can && <button onClick={() => patchList(list.filter((_, j) => j !== i))} data-testid={`checklist-remove-${i}`}><Trash2 className="h-3.5 w-3.5 text-slate-400 hover:text-red-600" /></button>}
            </li>
          ))}
        </ul>
        {can && (
          <form className="flex gap-2 border-t border-slate-100 p-3" onSubmit={(e) => { e.preventDefault(); if (item.trim()) { patchList([...list, { text: item.trim(), done: false }]); setItem(""); } }}>
            <input className={inputCls} value={item} onChange={(e) => setItem(e.target.value)} placeholder="Add a checklist item" data-testid="checklist-new-input" />
            <Button type="submit" size="sm" variant="outline" data-testid="checklist-add-button"><Plus className="h-4 w-4" /></Button>
          </form>
        )}
        {rec.depends_on?.length > 0 && (
          <div className="border-t border-slate-100 p-4 text-sm" data-testid="task-dependencies">
            <p className="mb-1 text-xs font-medium uppercase tracking-wider text-slate-400">Depends on</p>
            {(deps?.items || []).filter((t) => rec.depends_on.includes(t.id)).map((t) => (
              <p key={t.id} className="flex items-center gap-1.5">{t.status === "done" ? <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" /> : <span className="h-2 w-2 rounded-full bg-yellow-500" />}{t.number} {t.title}</p>
            ))}
          </div>
        )}
      </Panel>
      <Panel title={`Comments (${(rec.comments || []).length})`} testid="task-comments-panel">
        <ol className="max-h-72 space-y-3 overflow-y-auto p-4">
          {(rec.comments || []).map((c, i) => (
            <li key={i} className="rounded-md bg-slate-50 p-3 text-sm" data-testid={`task-comment-${i}`}>
              <p className="text-xs text-slate-500"><span className="font-semibold text-slate-700">{c.by}</span> · {fdatetime(c.at)}</p>
              <p className="mt-1 whitespace-pre-wrap text-slate-800">{c.text}</p>
            </li>
          ))}
          {!rec.comments?.length && <p className="text-sm text-slate-500">No comments yet.</p>}
        </ol>
        {can && (
          <form className="flex gap-2 border-t border-slate-100 p-3" onSubmit={(e) => { e.preventDefault(); run(() => api.post(`/v1/tasks/${rec.id}/actions/comment`, { text }), "Comment added"); setText(""); }}>
            <input className={inputCls} value={text} onChange={(e) => setText(e.target.value)} placeholder="Write a comment" required data-testid="task-comment-input" />
            <Button type="submit" size="sm" className="bg-yellow-400 text-slate-900 hover:bg-yellow-300" data-testid="task-comment-submit"><MessageSquare className="h-4 w-4" /></Button>
          </form>
        )}
      </Panel>
      {subs?.items?.length > 0 && (
        <Panel title="Subtasks" className="lg:col-span-2" testid="task-subtasks-panel">
          <DataTable testid="subtasks-table" rows={subs.items} columns={[{ key: "number", label: "ID", mono: true }, { key: "title" }, { key: "assignee_name", label: "Assignee" }, { key: "due_date", type: "date" }, { key: "status", type: "status" }]}
            onRowClick={(r) => (window.location.href = `/app/tasks/${r.id}`)} />
        </Panel>
      )}
    </div>
  );
}

export function DocumentPanel({ rec, reload }) {
  const { api, me } = useApi();
  const { data, error, reload: reloadAcks } = useFetch(`/documents/${rec.id}/acknowledgements`, [rec.id, rec.version, rec.ack_count]);
  const [note, setNote] = useState("");
  const manager = ["admin", "hr"].includes(me.user.role) && !me.user.read_only;
  const ack = async () => { try { await api.post(`/documents/${rec.id}/acknowledge`); toast.success("Acknowledged"); reloadAcks(); reload(); } catch (e) { toast.error(errMsg(e)); } };
  const upload = async (file) => {
    if (!file) return;
    try { const f = await uploadFile(api, file); await api.post(`/v1/library_documents/${rec.id}/actions/new_version`, { file_id: f.file_id, filename: f.filename, change_note: note }); toast.success("New version uploaded — approve it to publish"); setNote(""); reload(); }
    catch (e) { toast.error(errMsg(e)); }
  };
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <Panel title={rec.published ? `Acknowledgement · published v${rec.published.doc_version}` : "Acknowledgement"} testid="doc-ack-panel">
        <div className="space-y-3 p-4 text-sm">
          {error && <p className="text-red-600">{error}</p>}
          {rec.published && <button className="block font-medium text-yellow-700 hover:underline" onClick={() => openFile(api, rec.published.file_id)} data-testid="doc-open-published">Open published version (v{rec.published.doc_version})</button>}
          {!rec.published ? <p className="text-slate-500">Acknowledgements open once the document is approved.</p>
            : data?.acknowledged ? <p className="flex items-center gap-1.5 font-medium text-emerald-700" data-testid="doc-acknowledged"><CheckCircle2 className="h-4 w-4" />You acknowledged this version.</p>
            : <Button onClick={ack} className="bg-yellow-400 text-slate-900 hover:bg-yellow-300" data-testid="doc-acknowledge-button">I have read and understood this document</Button>}
          {manager && data?.items && (
            <div data-testid="doc-ack-list">
              <p className="mb-1 text-xs font-medium uppercase tracking-wider text-slate-400">{data.items.length} acknowledged</p>
              {data.items.map((a) => <p key={a.user_id} className="text-slate-700">{a.name} · <span className="text-xs text-slate-500">{fdatetime(a.at)}</span></p>)}
            </div>
          )}
        </div>
      </Panel>
      <Panel title="Versions" testid="doc-versions-panel">
        <ul className="divide-y divide-slate-100 text-sm">
          {manager ? <li className="flex items-center justify-between px-4 py-2"><span className="font-semibold">v{rec.doc_version || 1} (latest) · {rec.status}</span>
            <button className="text-yellow-700 hover:underline" onClick={() => openFile(api, rec.file_id)} data-testid="doc-open-current">Open</button></li>
            : <li className="px-4 py-2 text-slate-600">Published v{rec.published?.doc_version} · approved by {rec.published?.approved_by}{rec.status === "draft" && " · a newer version is under review"}</li>}
          {manager && [...(rec.versions || [])].reverse().map((v) => (
            <li key={v.doc_version} className="flex items-center justify-between px-4 py-2 text-slate-600"><span>v{v.doc_version} · {v.status}{v.approved_by ? ` · approved by ${v.approved_by}` : ""}</span>
              {manager && <button className="text-yellow-700 hover:underline" onClick={() => openFile(api, v.file_id)} data-testid={`doc-open-v${v.doc_version}`}>Open</button>}</li>
          ))}
        </ul>
        {manager && rec.status !== "archived" && (
          <div className="flex flex-wrap items-center gap-2 border-t border-slate-100 p-3">
            <input className={`${inputCls} flex-1`} value={note} onChange={(e) => setNote(e.target.value)} placeholder="What changed?" data-testid="doc-change-note-input" />
            <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-md border border-slate-200 px-3 py-2 text-sm font-medium hover:border-yellow-500" data-testid="doc-new-version-button">
              <FileUp className="h-4 w-4" />Upload new version<input type="file" className="hidden" data-testid="doc-new-version-input" onChange={(e) => upload(e.target.files?.[0])} />
            </label>
          </div>
        )}
      </Panel>
    </div>
  );
}

export function AssetPanel({ rec }) {
  return (
    <Panel title="Custody & maintenance history" testid="asset-movements-panel">
      <DataTable testid="asset-movements-table" rows={[...(rec.movements || [])].reverse()}
        columns={[{ key: "kind", type: "label", label: "Event" }, { key: "custodian", label: "Custodian" }, { key: "note" }, { key: "by" }, { key: "at", label: "When", type: "date" }]} />
    </Panel>
  );
}

export function ScanReceiptButton() {
  const { api } = useApi();
  const [busy, setBusy] = useState(false);
  const go = async (file) => {
    if (!file) return;
    if (!file.type.startsWith("image/")) return toast.error("Choose a photo (JPG, PNG or WEBP)");
    setBusy(true);
    try {
      const f = await uploadFile(api, file);
      const r = await api.post("/expenses/scan", { file_id: f.file_id }, { timeout: 120000 });
      toast.success(`Draft claim ${r.data.number} created — check the details and submit`);
      window.location.assign(`/app/expense_claims/${r.data.id}`);
    } catch (e) { toast.error(errMsg(e)); } finally { setBusy(false); }
  };
  return (
    <label className={`inline-flex cursor-pointer items-center gap-1.5 rounded-md border border-yellow-400 bg-yellow-50 px-3 py-2 text-sm font-semibold text-slate-900 hover:bg-yellow-100 ${busy ? "pointer-events-none opacity-60" : ""}`} data-testid="scan-receipt-button">
      <Camera className="h-4 w-4" />{busy ? "Reading receipt…" : "Scan receipt"}
      <input type="file" accept="image/*" capture="environment" className="hidden" data-testid="scan-receipt-input" onChange={(e) => go(e.target.files?.[0])} />
    </label>
  );
}

export function ProjectMoney({ rec }) {
  const { me } = useApi();
  const { data } = useFetch(`/projects/${rec.id}/financials`, [rec.id, rec.version]);
  const ms = useFetch(me.permissions.project_milestones?.read ? `/v1/project_milestones?project_id=${rec.id}&limit=50` : null, [rec.id]);
  if (!data) return null;
  const money = (v) => `₹${Number(v || 0).toLocaleString("en-IN", { maximumFractionDigits: 0 })}`;
  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <Panel title="Project profitability" testid="project-financials">
        <dl className="grid grid-cols-2 gap-4 p-4 text-sm sm:grid-cols-3">
          {[["Billed revenue", data.revenue, "fin-revenue"], ["Outstanding", data.outstanding, "fin-outstanding"], ["Labour cost", data.labour_cost, "fin-labour"],
            ["Expenses", data.expenses, "fin-expenses"], ["Margin", data.margin, "fin-margin"], ["Milestones to bill", data.milestones_pending, "fin-milestones"]].map(([l, v, t]) => (
            <div key={t}><dt className="text-xs uppercase tracking-wider text-slate-400">{l}</dt><dd className={`font-num font-semibold ${t === "fin-margin" && v < 0 ? "text-red-600" : "text-slate-900"}`} data-testid={t}>{money(v)}</dd></div>
          ))}
        </dl>
        <p className="px-4 pb-3 text-xs text-slate-500">Margin {data.margin_pct}% · labour at ₹{data.cost_rate}/h · {data.unbilled_hours} approved hours not yet billed</p>
      </Panel>
      <Panel title="Billing milestones" testid="project-milestones-panel">
        {ms.data?.items?.length ? <DataTable testid="project-milestones-table" rows={ms.data.items} onRowClick={(r) => window.location.assign(`/app/project_milestones/${r.id}`)}
          columns={[{ key: "name" }, { key: "amount", type: "inr" }, { key: "due_date", type: "date" }, { key: "status", type: "status" }]} />
          : <p className="p-4 text-sm text-slate-500">No milestones yet. Add them under Projects › Milestones.</p>}
      </Panel>
    </div>
  );
}
