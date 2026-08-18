import React, { useEffect, useState } from "react";
import { Wallet as WalletIcon, Plus, ArrowUp, ArrowDown, WhatsappLogo, QrCode, Megaphone, Sparkle, ArrowClockwise, Check } from "@phosphor-icons/react";
import { PageLoader } from "../../components/shared";
import { Button } from "../../components/ui/button";
import { Input } from "../../components/ui/input";
import { Textarea } from "../../components/ui/textarea";
import { Tabs, TabsList, TabsTrigger, TabsContent } from "../../components/ui/tabs";
import { toast } from "sonner";
import api, { money, apiErr } from "../../lib/api";
import { loadRazorpay } from "../../lib/razorpay";
import { useAuth } from "../../context/AuthContext";

const QUICK = [500, 1000, 2000, 5000];
const PRICE_META = {
  whatsapp_message: { label: "WhatsApp message", icon: WhatsappLogo, unit: "per message" },
  qr_ticket: { label: "QR ticket", icon: QrCode, unit: "per pass generated" },
  marketing_campaign: { label: "Marketing campaign", icon: Megaphone, unit: "per campaign" },
};

export default function Wallet() {
  const { user, refreshUser } = useAuth();
  const [data, setData] = useState(null);
  const [amount, setAmount] = useState(1000);
  const [busy, setBusy] = useState(false);
  const [templates, setTemplates] = useState([]);

  const load = () => Promise.all([api.get("/organizer/wallet"), api.get("/organizer/wa-templates")])
    .then(([w, t]) => { setData(w.data); setTemplates(t.data.templates); });
  useEffect(() => { load(); }, []);

  const recharge = async () => {
    const amt = Number(amount);
    if (!amt || amt < 100) { toast.error("Minimum recharge is ₹100."); return; }
    setBusy(true);
    try {
      const { data: order } = await api.post("/organizer/wallet/recharge/order", { amount: amt });
      if (!order.enabled) {
        toast.success(order.message || "Wallet recharged.");
        await load(); await refreshUser(); setBusy(false); return;
      }
      await loadRazorpay();
      const rzp = new window.Razorpay({
        key: order.key_id, amount: order.amount, currency: order.currency, order_id: order.order_id,
        name: "Eventra · Services Wallet", description: `Add ${money(amt)} to wallet`,
        prefill: { name: user?.name || "", email: user?.email || "", contact: user?.mobile || "" },
        theme: { color: "#E63946" },
        handler: async (r) => {
          try {
            const { data: res } = await api.post("/organizer/wallet/recharge/verify", {
              razorpay_order_id: r.razorpay_order_id, razorpay_payment_id: r.razorpay_payment_id, razorpay_signature: r.razorpay_signature });
            toast.success(res.message); await load(); await refreshUser();
          } catch (e) { toast.error(apiErr(e)); } finally { setBusy(false); }
        },
        modal: { ondismiss: () => { setBusy(false); toast.info("Recharge cancelled."); } },
      });
      rzp.on("payment.failed", (resp) => { toast.error(resp?.error?.description || "Payment failed."); setBusy(false); });
      rzp.open();
    } catch (e) { toast.error(apiErr(e)); setBusy(false); }
  };

  if (!data) return <PageLoader />;
  const sym = data.currency_symbol || "₹";

  return (
    <div className="max-w-4xl">
      <div className="overline mb-1">Monetization</div>
      <h1 className="font-heading text-3xl md:text-4xl font-semibold tracking-tight mb-6">Services Wallet</h1>

      <Tabs defaultValue="wallet">
        <TabsList className="mb-6">
          <TabsTrigger value="wallet" data-testid="tab-wallet">Wallet</TabsTrigger>
          <TabsTrigger value="templates" data-testid="tab-templates">WhatsApp Templates</TabsTrigger>
        </TabsList>

        <TabsContent value="wallet" className="space-y-6">
          <div className="grid md:grid-cols-2 gap-5">
            <div className="rounded-xl border border-border bg-foreground text-background p-6" data-testid="wallet-balance-card">
              <div className="flex items-center gap-2 text-background/70 text-sm"><WalletIcon size={18} weight="fill" /> Current balance</div>
              <div className="font-heading text-4xl font-bold tracking-tight mt-2" data-testid="wallet-balance">{money(data.balance, sym)}</div>
              <p className="text-xs text-background/60 mt-2">Used to pay for WhatsApp messages, QR ticket generation and marketing.</p>
            </div>
            <div className="rounded-xl border border-border bg-card p-6">
              <div className="font-semibold mb-3">Recharge wallet</div>
              <div className="flex flex-wrap gap-2 mb-3">
                {QUICK.map((q) => (
                  <button key={q} onClick={() => setAmount(q)} data-testid={`quick-${q}`}
                    className={`px-3 py-1.5 rounded-full border text-sm font-medium transition-colors ${Number(amount) === q ? "border-primary bg-primary/5 text-primary" : "border-border hover:border-foreground/30"}`}>
                    {money(q, sym)}
                  </button>
                ))}
              </div>
              <div className="flex gap-2">
                <div className="relative flex-1">
                  <span className="absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground">{sym}</span>
                  <Input type="number" value={amount} onChange={(e) => setAmount(e.target.value)} className="pl-7 h-11" data-testid="recharge-amount" />
                </div>
                <Button onClick={recharge} disabled={busy} className="rounded-full h-11 px-5" data-testid="recharge-btn">
                  <Plus className="mr-1" /> {busy ? "…" : "Add money"}
                </Button>
              </div>
              {!data.razorpay_enabled && <p className="text-xs text-muted-foreground mt-2">Simulated recharge (Razorpay not configured).</p>}
            </div>
          </div>

          <div>
            <div className="overline mb-3">Per-action pricing</div>
            <div className="grid sm:grid-cols-3 gap-4">
              {Object.entries(data.pricing || {}).map(([k, v]) => {
                const m = PRICE_META[k] || { label: k, icon: Sparkle, unit: "" };
                const Icon = m.icon;
                return (
                  <div key={k} className="rounded-xl border border-border bg-card p-4" data-testid={`price-${k}`}>
                    <Icon size={20} className="text-primary" weight="fill" />
                    <div className="font-heading font-semibold mt-2">{money(v, sym)}</div>
                    <div className="text-xs text-muted-foreground">{m.label} · {m.unit}</div>
                  </div>
                );
              })}
            </div>
          </div>

          <div>
            <div className="overline mb-3">Transactions</div>
            {(data.transactions || []).length === 0 ? (
              <p className="text-sm text-muted-foreground">No transactions yet. Recharge to get started.</p>
            ) : (
              <div className="rounded-xl border border-border bg-card divide-y divide-border" data-testid="wallet-transactions">
                {data.transactions.map((t) => (
                  <div key={t.id} className="flex items-center justify-between p-3.5" data-testid={`txn-${t.id}`}>
                    <div className="flex items-center gap-3 min-w-0">
                      <span className={`w-8 h-8 grid place-items-center rounded-full ${t.amount >= 0 ? "bg-emerald-100 text-emerald-700" : "bg-red-100 text-red-600"}`}>
                        {t.amount >= 0 ? <ArrowDown size={15} /> : <ArrowUp size={15} />}
                      </span>
                      <div className="min-w-0">
                        <div className="text-sm font-medium truncate">{t.reason}</div>
                        <div className="text-xs text-muted-foreground">{new Date(t.created_at).toLocaleString("en-IN")}</div>
                      </div>
                    </div>
                    <div className="text-right shrink-0">
                      <div className={`font-semibold ${t.amount >= 0 ? "text-emerald-700" : "text-foreground"}`}>{t.amount >= 0 ? "+" : ""}{money(t.amount, sym)}</div>
                      <div className="text-xs text-muted-foreground">Bal {money(t.balance_after, sym)}</div>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </TabsContent>

        <TabsContent value="templates" className="space-y-5">
          <p className="text-sm text-muted-foreground">Customize the WhatsApp messages sent to your attendees. Use the variable chips as placeholders — every save is AI-checked for spam and policy compliance.</p>
          {templates.map((t) => <TemplateCard key={t.type} tpl={t} onSaved={load} />)}
        </TabsContent>
      </Tabs>
    </div>
  );
}

function TemplateCard({ tpl, onSaved }) {
  const [body, setBody] = useState(tpl.body);
  const [busy, setBusy] = useState(false);
  const dirty = body !== tpl.body;

  const insertVar = (v) => setBody((b) => `${b}{${v}}`);

  const save = async () => {
    setBusy(true);
    try { const { data } = await api.put(`/organizer/wa-templates/${tpl.type}`, { body }); toast.success(data.message); onSaved(); }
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
        <div className="flex items-center gap-2 font-semibold"><WhatsappLogo size={18} className="text-emerald-600" weight="fill" /> {tpl.label}</div>
        {tpl.custom && <span className="text-xs px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-700 inline-flex items-center gap-1"><Check size={12} /> Customized</span>}
      </div>
      <Textarea value={body} onChange={(e) => setBody(e.target.value)} rows={3} className="text-sm" data-testid={`tpl-body-${tpl.type}`} />
      <div className="flex flex-wrap gap-1.5 mt-3">
        {tpl.variables.map((v) => (
          <button key={v} onClick={() => insertVar(v)} data-testid={`var-${tpl.type}-${v}`}
            className="text-xs px-2 py-1 rounded-md bg-muted hover:bg-primary/10 hover:text-primary transition-colors font-mono">{`{${v}}`}</button>
        ))}
      </div>
      <div className="flex items-center gap-2 mt-4">
        <Button size="sm" onClick={save} disabled={busy || !dirty} className="rounded-full" data-testid={`tpl-save-${tpl.type}`}>{busy ? "Checking…" : "Save"}</Button>
        {tpl.custom && <Button size="sm" variant="ghost" onClick={reset} disabled={busy} data-testid={`tpl-reset-${tpl.type}`}><ArrowClockwise size={14} className="mr-1" /> Reset</Button>}
      </div>
    </div>
  );
}
