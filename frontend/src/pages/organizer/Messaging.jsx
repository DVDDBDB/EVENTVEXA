import React, { useEffect, useState } from "react";
import { WhatsappLogo, Check, ArrowClockwise, ChatCircleText, ShieldCheck, WarningCircle, XCircle } from "@phosphor-icons/react";
import { PageLoader } from "../../components/shared";
import { Button } from "../../components/ui/button";
import { Textarea } from "../../components/ui/textarea";
import { toast } from "sonner";
import api, { apiErr } from "../../lib/api";

const STATUS_UI = {
  approved: { label: "Approved", cls: "bg-emerald-100 text-emerald-700", icon: ShieldCheck },
  changes_required: { label: "Changes required", cls: "bg-amber-100 text-amber-800", icon: WarningCircle },
  rejected: { label: "Rejected", cls: "bg-red-100 text-red-700", icon: XCircle },
};

export default function Messaging() {
  const [templates, setTemplates] = useState(null);
  const load = () => api.get("/organizer/wa-templates").then((r) => setTemplates(r.data.templates));
  useEffect(() => { load(); }, []);
  if (!templates) return <PageLoader />;
  return (
    <div className="max-w-3xl">
      <div className="overline mb-1">Communication</div>
      <h1 className="font-heading text-3xl md:text-4xl font-semibold tracking-tight mb-2">WhatsApp / SMS Templates</h1>
      <p className="text-sm text-muted-foreground mb-6">Default templates are auto-created for every public-event workflow. Edit any message — each save goes through <b>AI Policy Review</b> before activation. Event image + secure links are attached automatically where supported.</p>
      <div className="space-y-4">{templates.map((t) => <TemplateCard key={t.type} tpl={t} onSaved={load} />)}</div>
    </div>
  );
}

function TemplateCard({ tpl, onSaved }) {
  const [body, setBody] = useState(tpl.body);
  const [busy, setBusy] = useState(false);
  const dirty = body !== tpl.body;
  const status = tpl.moderation ? (tpl.moderation.approved ? "approved" : "rejected") : "approved";
  const S = STATUS_UI[status] || STATUS_UI.approved;

  const save = async () => {
    setBusy(true);
    try { const { data } = await api.put(`/organizer/wa-templates/${tpl.type}`, { body }); toast.success(data.message + " (AI approved)"); onSaved(); }
    catch (e) { toast.error(apiErr(e)); } finally { setBusy(false); }
  };
  const reset = async () => {
    setBusy(true);
    try { const { data } = await api.post(`/organizer/wa-templates/${tpl.type}/reset`); setBody(data.body); toast.success("Reset to default."); onSaved(); }
    catch (e) { toast.error(apiErr(e)); } finally { setBusy(false); }
  };

  return (
    <div className="rounded-xl border border-border bg-card p-5" data-testid={`tpl-${tpl.type}`}>
      <div className="flex items-center justify-between mb-3">
        <div className="flex items-center gap-2 font-semibold"><ChatCircleText size={18} className="text-emerald-600" weight="fill" /> {tpl.label}</div>
        {tpl.custom && (
          <span className={`text-xs px-2 py-0.5 rounded-full inline-flex items-center gap-1 ${S.cls}`} data-testid={`tpl-status-${tpl.type}`}>
            <S.icon size={12} /> {S.label}
          </span>
        )}
      </div>
      <Textarea value={body} onChange={(e) => setBody(e.target.value)} rows={3} className="text-sm" data-testid={`tpl-body-${tpl.type}`} />
      <div className="flex flex-wrap gap-1.5 mt-3">
        {tpl.variables.map((v) => (
          <button key={v} onClick={() => setBody((b) => `${b}{${v}}`)} data-testid={`var-${tpl.type}-${v}`}
            className="text-xs px-2 py-1 rounded-md bg-muted hover:bg-primary/10 hover:text-primary transition-colors font-mono">{`{${v}}`}</button>
        ))}
      </div>
      {tpl.moderation && !tpl.moderation.approved && tpl.moderation.reason && (
        <p className="text-xs text-red-600 mt-2">Reason: {tpl.moderation.reason}</p>
      )}
      <div className="flex items-center gap-2 mt-4">
        <Button size="sm" onClick={save} disabled={busy || !dirty} className="rounded-full" data-testid={`tpl-save-${tpl.type}`}>{busy ? "AI reviewing…" : "Save & review"}</Button>
        {tpl.custom && <Button size="sm" variant="ghost" onClick={reset} disabled={busy} data-testid={`tpl-reset-${tpl.type}`}><ArrowClockwise size={14} className="mr-1" /> Reset</Button>}
      </div>
    </div>
  );
}
