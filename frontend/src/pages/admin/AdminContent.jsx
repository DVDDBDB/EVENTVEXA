import React, { useEffect, useState } from "react";
import { PageLoader } from "../../components/shared";
import { Button } from "../../components/ui/button";
import { Input } from "../../components/ui/input";
import { Label } from "../../components/ui/label";
import { Textarea } from "../../components/ui/textarea";
import { Tabs, TabsList, TabsTrigger, TabsContent } from "../../components/ui/tabs";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "../../components/ui/select";
import { Plus, Trash } from "@phosphor-icons/react";
import { toast } from "sonner";
import api, { apiErr } from "../../lib/api";

export default function AdminContent() {
  const [legal, setLegal] = useState([]);
  const [faqs, setFaqs] = useState([]);
  const [competitors, setCompetitors] = useState([]);
  const [cms, setCms] = useState(null);
  const [loading, setLoading] = useState(true);
  const [sel, setSel] = useState(null);
  const [nfaq, setNfaq] = useState({ question: "", answer: "", audience: "all" });
  const [ncomp, setNcomp] = useState({ competitor: "", service: "", fee: "", commission: "" });
  const [msgTpls, setMsgTpls] = useState([]);

  const load = () => Promise.all([api.get("/admin/legal"), api.get("/admin/faqs"), api.get("/admin/competitors"), api.get("/admin/cms"), api.get("/admin/msg-templates")])
    .then(([l, f, c, m, t]) => { setLegal(l.data.docs); setFaqs(f.data.faqs); setCompetitors(c.data.competitors); setCms(m.data || { support: {} }); setMsgTpls(t.data.templates); setSel(l.data.docs[0]); }).finally(() => setLoading(false));
  useEffect(() => { load(); }, []);

  const overrideTpl = async (tid, approved) => {
    try { await api.post(`/admin/msg-templates/${encodeURIComponent(tid)}/override`, { approved }); toast.success(approved ? "Approved by override." : "Rejected by override."); load(); }
    catch (e) { toast.error(apiErr(e)); }
  };

  const saveLegal = async () => { await api.put(`/admin/legal/${sel.slug}`, { title: sel.title, content: sel.content, published: true }); toast.success("Saved new version."); load(); };
  const addFaq = async () => { if (!nfaq.question) return; await api.post("/admin/faqs", nfaq); setNfaq({ question: "", answer: "", audience: "all" }); toast.success("FAQ added."); load(); };
  const delFaq = async (id) => { await api.delete(`/admin/faqs/${id}`); load(); };
  const addComp = async () => { if (!ncomp.competitor) return; await api.post("/admin/competitors", ncomp); setNcomp({ competitor: "", service: "", fee: "", commission: "" }); toast.success("Added."); load(); };
  const delComp = async (id) => { await api.delete(`/admin/competitors/${id}`); load(); };
  const saveCms = async () => { await api.put("/admin/cms", cms); toast.success("CMS updated."); };

  if (loading || !cms) return <PageLoader />;

  return (
    <div>
      <div className="overline mb-1">Content</div>
      <h1 className="font-heading text-3xl md:text-4xl font-semibold tracking-tight mb-6">CMS, Legal & Competitors</h1>
      <Tabs defaultValue="legal">
        <TabsList className="mb-6 flex-wrap h-auto"><TabsTrigger value="legal">Legal</TabsTrigger><TabsTrigger value="faqs">FAQs</TabsTrigger><TabsTrigger value="competitors">Competitors</TabsTrigger><TabsTrigger value="cms">CMS</TabsTrigger><TabsTrigger value="msgs" data-testid="tab-msg-reviews">Msg Reviews</TabsTrigger></TabsList>

        <TabsContent value="legal">
          <div className="flex gap-2 mb-4 flex-wrap">
            {legal.map((d) => <button key={d.slug} onClick={() => setSel(d)} className={`px-3 h-9 rounded-full text-sm border ${sel?.slug === d.slug ? "bg-foreground text-background border-foreground" : "border-border"}`}>{d.title}</button>)}
          </div>
          {sel && (
            <div className="rounded-xl border border-border bg-card p-5 space-y-3">
              <div><Label>Title</Label><Input value={sel.title} onChange={(e) => setSel({ ...sel, title: e.target.value })} className="mt-1.5" /></div>
              <div><Label>Content (HTML) · v{sel.version}</Label><Textarea value={sel.content} onChange={(e) => setSel({ ...sel, content: e.target.value })} rows={8} className="mt-1.5 font-mono text-xs" data-testid="legal-content" /></div>
              <Button onClick={saveLegal} className="rounded-full" data-testid="save-legal">Save & publish new version</Button>
            </div>
          )}
        </TabsContent>

        <TabsContent value="faqs">
          <div className="rounded-xl border border-border bg-card p-4 mb-4 space-y-2">
            <Input value={nfaq.question} onChange={(e) => setNfaq({ ...nfaq, question: e.target.value })} placeholder="Question" data-testid="faq-q" />
            <Textarea value={nfaq.answer} onChange={(e) => setNfaq({ ...nfaq, answer: e.target.value })} placeholder="Answer" rows={2} data-testid="faq-a" />
            <div className="flex gap-2">
              <Select value={nfaq.audience} onValueChange={(v) => setNfaq({ ...nfaq, audience: v })}><SelectTrigger className="w-40"><SelectValue /></SelectTrigger><SelectContent><SelectItem value="all">All</SelectItem><SelectItem value="customer">Customers</SelectItem><SelectItem value="organizer">Organizers</SelectItem></SelectContent></Select>
              <Button onClick={addFaq} className="rounded-full" data-testid="add-faq"><Plus className="mr-1" /> Add FAQ</Button>
            </div>
          </div>
          <div className="rounded-xl border border-border bg-card divide-y divide-border">
            {faqs.map((f) => <div key={f.id} className="flex items-center justify-between p-3"><div><div className="font-medium text-sm">{f.question}</div><div className="text-xs text-muted-foreground">{f.audience}</div></div><button onClick={() => delFaq(f.id)} className="text-destructive"><Trash size={15} /></button></div>)}
          </div>
        </TabsContent>

        <TabsContent value="competitors">
          <div className="rounded-xl border border-border bg-card p-4 mb-4 grid sm:grid-cols-5 gap-2 items-end">
            <Input value={ncomp.competitor} onChange={(e) => setNcomp({ ...ncomp, competitor: e.target.value })} placeholder="Competitor" data-testid="comp-name" />
            <Input value={ncomp.service} onChange={(e) => setNcomp({ ...ncomp, service: e.target.value })} placeholder="Service" />
            <Input value={ncomp.fee} onChange={(e) => setNcomp({ ...ncomp, fee: e.target.value })} placeholder="Fee" />
            <Input value={ncomp.commission} onChange={(e) => setNcomp({ ...ncomp, commission: e.target.value })} placeholder="Commission" />
            <Button onClick={addComp} className="rounded-full" data-testid="add-comp"><Plus className="mr-1" /> Add</Button>
          </div>
          <div className="rounded-xl border border-border bg-card divide-y divide-border">
            {competitors.map((c) => <div key={c.id} className="flex items-center justify-between p-3"><div className="text-sm"><b>{c.competitor}</b> · {c.service} · fee {c.fee} · comm {c.commission}</div><button onClick={() => delComp(c.id)} className="text-destructive"><Trash size={15} /></button></div>)}
          </div>
          <p className="text-xs text-muted-foreground mt-3">Admin-only reference. Manually tracked — no scraping.</p>
        </TabsContent>

        <TabsContent value="cms">
          <div className="rounded-xl border border-border bg-card p-5 space-y-3 max-w-lg">
            <div><Label>Hero title</Label><Input value={cms.hero_title || ""} onChange={(e) => setCms({ ...cms, hero_title: e.target.value })} className="mt-1.5" /></div>
            <div className="grid grid-cols-2 gap-3">
              <div><Label>Support phone</Label><Input value={cms.support?.phone || ""} onChange={(e) => setCms({ ...cms, support: { ...cms.support, phone: e.target.value } })} className="mt-1.5" /></div>
              <div><Label>WhatsApp</Label><Input value={cms.support?.whatsapp || ""} onChange={(e) => setCms({ ...cms, support: { ...cms.support, whatsapp: e.target.value } })} className="mt-1.5" /></div>
              <div><Label>Support email</Label><Input value={cms.support?.email || ""} onChange={(e) => setCms({ ...cms, support: { ...cms.support, email: e.target.value } })} className="mt-1.5" /></div>
              <div><Label>Hours</Label><Input value={cms.support?.hours || ""} onChange={(e) => setCms({ ...cms, support: { ...cms.support, hours: e.target.value } })} className="mt-1.5" /></div>
            </div>
            <Button onClick={saveCms} className="rounded-full" data-testid="save-cms">Save CMS</Button>
          </div>
        </TabsContent>

        <TabsContent value="msgs">
          <p className="text-sm text-muted-foreground mb-4">Organizer event messages and their AI Policy Review verdict. You can override the AI decision — approvals let the message send; rejections block it.</p>
          {msgTpls.length === 0 ? (
            <div className="rounded-xl border border-border bg-card p-8 text-center text-sm text-muted-foreground" data-testid="msg-reviews-empty">No organizer message templates have been edited yet.</div>
          ) : (
            <div className="space-y-3" data-testid="msg-reviews-list">
              {msgTpls.map((t) => {
                const status = t.moderation?.status || (t.moderation?.approved ? "approved" : "rejected");
                const cls = status === "approved" ? "bg-emerald-500/15 text-emerald-300 border border-emerald-500/25" : "bg-red-500/15 text-red-300 border border-red-500/25";
                return (
                  <div key={t.tid} className="rounded-xl border border-border bg-card p-4" data-testid={`msg-review-${t.tid}`}>
                    <div className="flex items-center justify-between gap-2 flex-wrap mb-2">
                      <div className="text-sm"><b>{t.label}</b> <span className="text-muted-foreground">· {t.event} · {t.organizer}</span></div>
                      <span className={`text-xs px-2 py-0.5 rounded-full ${cls}`} data-testid={`msg-review-status-${t.tid}`}>{status}{t.moderation?.admin_override ? " (override)" : ""}</span>
                    </div>
                    <p className="text-sm bg-muted/50 rounded-lg p-2.5 whitespace-pre-wrap">{t.body}</p>
                    {t.moderation?.reason && <p className="text-xs text-red-600 mt-1.5">AI reason: {t.moderation.reason}</p>}
                    <div className="flex gap-2 mt-3">
                      <Button size="sm" onClick={() => overrideTpl(t.tid, true)} className="rounded-full" data-testid={`msg-approve-${t.tid}`}>Approve</Button>
                      <Button size="sm" variant="outline" onClick={() => overrideTpl(t.tid, false)} className="rounded-full" data-testid={`msg-reject-${t.tid}`}>Reject</Button>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </TabsContent>
      </Tabs>
    </div>
  );
}
