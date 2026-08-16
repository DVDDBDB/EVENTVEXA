import React, { useEffect, useState } from "react";
import { useParams, useNavigate, useSearchParams } from "react-router-dom";
import { Sparkle, Plus, Trash, UploadSimple, FloppyDisk, Eye, ArrowLeft } from "@phosphor-icons/react";
import { PageLoader, SmartImage } from "../../components/shared";
import { Button } from "../../components/ui/button";
import { Input } from "../../components/ui/input";
import { Label } from "../../components/ui/label";
import { Textarea } from "../../components/ui/textarea";
import { Switch } from "../../components/ui/switch";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "../../components/ui/select";
import { toast } from "sonner";
import api, { money, apiErr } from "../../lib/api";
import { useConfig } from "../../lib/useConfig";

const TYPES = ["Early Bird", "Regular", "VIP", "Group"];
const PRESETS = [
  "https://images.unsplash.com/photo-1533174072545-7a4b6ad7a6c3?w=1200&q=80&auto=format&fit=crop",
  "https://images.unsplash.com/photo-1470229722913-7c0e2dbbafd3?w=1200&q=80&auto=format&fit=crop",
  "https://images.unsplash.com/photo-1521424159246-e4a66f267e4b?w=1200&q=80&auto=format&fit=crop",
  "https://images.unsplash.com/photo-1603646315107-acbf16a28c6e?w=1200&q=80&auto=format&fit=crop",
];

const blank = () => ({
  title: "", description: "", banner: "", venue: "", city: "", genre: "", age_restriction: "All ages",
  terms: "", is_free: false, highlights: [], tags: [], images: [],
  ticket_categories: [{ name: "Regular", type: "Regular", price: 499, quantity: 200 }],
  shows: [{ date: "", time: "19:00" }],
});

export default function EventEditor() {
  const { id } = useParams();
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const { cities, genres } = useConfig();
  const [ev, setEv] = useState(id ? null : blank());
  const [showAI, setShowAI] = useState(params.get("ai") === "1");
  const [prompt, setPrompt] = useState("");
  const [aiBusy, setAiBusy] = useState(false);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (id) api.get(`/organizer/events/${id}`).then((r) => setEv(r.data)).catch(() => toast.error("Event not found"));
  }, [id]);

  const set = (k, v) => setEv((e) => ({ ...e, [k]: v }));

  const aiGenerate = async () => {
    if (!prompt.trim()) return;
    setAiBusy(true);
    try {
      const { data } = await api.post("/ai/organizer/event-draft", { prompt });
      toast.success("AI draft created! Review and edit below.");
      if (data.missing_fields?.length) toast.info("Add: " + data.missing_fields.join(", "));
      navigate(`/organizer/events/${data.event.id}/edit`);
      setEv(data.event); setShowAI(false);
    } catch (e) { toast.error(apiErr(e)); } finally { setAiBusy(false); }
  };

  const payload = () => ({
    ...ev,
    highlights: Array.isArray(ev.highlights) ? ev.highlights : String(ev.highlights || "").split(",").map((s) => s.trim()).filter(Boolean),
    tags: Array.isArray(ev.tags) ? ev.tags : String(ev.tags || "").split(",").map((s) => s.trim()).filter(Boolean),
  });

  const save = async () => {
    setSaving(true);
    try {
      if (id) { await api.put(`/organizer/events/${id}`, payload()); toast.success("Saved."); }
      else { const { data } = await api.post("/organizer/events", payload()); toast.success("Draft created."); navigate(`/organizer/events/${data.id}/edit`); }
    } catch (e) { toast.error(apiErr(e)); } finally { setSaving(false); }
  };

  const publish = async () => {
    setSaving(true);
    try { await api.put(`/organizer/events/${id}`, payload()); const { data } = await api.post(`/organizer/events/${id}/publish`); toast.success(data.message); navigate("/organizer/events"); }
    catch (e) { toast.error(apiErr(e)); } finally { setSaving(false); }
  };

  if (!ev) return <PageLoader />;
  const cats = ev.ticket_categories || [];
  const shows = ev.shows || [];

  return (
    <div className="max-w-3xl">
      <button onClick={() => navigate("/organizer/events")} className="inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground mb-4"><ArrowLeft size={16} /> My Events</button>
      <h1 className="font-heading text-3xl font-semibold tracking-tight mb-1">{id ? "Edit event" : "Create event"}</h1>
      <p className="text-muted-foreground mb-6">Drafts are always editable. Publishing requires admin approval.</p>

      {/* AI create */}
      {!id && (
        <div className="rounded-xl border border-primary/30 bg-primary/5 p-5 mb-6">
          <button onClick={() => setShowAI((s) => !s)} className="flex items-center gap-2 font-heading font-semibold" data-testid="toggle-ai-create">
            <Sparkle weight="fill" className="text-primary" /> Create with AI {showAI ? "▲" : "▼"}
          </button>
          {showAI && (
            <div className="mt-4">
              <Textarea value={prompt} onChange={(e) => setPrompt(e.target.value)} rows={2} data-testid="ai-prompt"
                placeholder='e.g. "Create a Gujarati comedy event in Ahmedabad for 800 people next Saturday"' />
              <Button onClick={aiGenerate} disabled={aiBusy} className="rounded-full mt-3" data-testid="ai-generate">
                {aiBusy ? "Generating…" : <><Sparkle weight="fill" className="mr-1.5" /> Generate draft</>}
              </Button>
            </div>
          )}
        </div>
      )}

      <div className="space-y-5">
        {/* banner */}
        <div className="rounded-xl border border-border bg-card p-5">
          <Label className="mb-2 block">Banner image</Label>
          {ev.banner && <div className="mb-3 max-w-md"><SmartImage src={ev.banner} alt="banner" ratio="video" /></div>}
          <Input value={ev.banner || ""} onChange={(e) => set("banner", e.target.value)} placeholder="Image URL" data-testid="ev-banner" />
          <div className="flex gap-2 mt-3">
            {PRESETS.map((p) => <button key={p} onClick={() => set("banner", p)} className="w-16 h-10 rounded overflow-hidden border border-border btn-press"><img src={p} alt="" className="w-full h-full object-cover" /></button>)}
          </div>
        </div>

        <div className="rounded-xl border border-border bg-card p-5 space-y-4">
          <div><Label className="mb-1.5 block">Title</Label><Input value={ev.title} onChange={(e) => set("title", e.target.value)} data-testid="ev-title" /></div>
          <div><Label className="mb-1.5 block">Description</Label><Textarea value={ev.description} onChange={(e) => set("description", e.target.value)} rows={4} data-testid="ev-desc" /></div>
          <div className="grid sm:grid-cols-2 gap-4">
            <div><Label className="mb-1.5 block">City</Label>
              <Select value={ev.city || ""} onValueChange={(v) => set("city", v)}><SelectTrigger data-testid="ev-city"><SelectValue placeholder="Select" /></SelectTrigger>
                <SelectContent>{cities.map((c) => <SelectItem key={c.id} value={c.name}>{c.name}</SelectItem>)}</SelectContent></Select>
            </div>
            <div><Label className="mb-1.5 block">Genre</Label>
              <Select value={ev.genre || ""} onValueChange={(v) => set("genre", v)}><SelectTrigger data-testid="ev-genre"><SelectValue placeholder="Select" /></SelectTrigger>
                <SelectContent>{genres.map((g) => <SelectItem key={g.id} value={g.name}>{g.name}</SelectItem>)}</SelectContent></Select>
            </div>
            <div><Label className="mb-1.5 block">Venue</Label><Input value={ev.venue || ""} onChange={(e) => set("venue", e.target.value)} data-testid="ev-venue" /></div>
            <div><Label className="mb-1.5 block">Age restriction</Label><Input value={ev.age_restriction || ""} onChange={(e) => set("age_restriction", e.target.value)} /></div>
          </div>
          <label className="flex items-center gap-2 text-sm"><Switch checked={ev.is_free} onCheckedChange={(v) => set("is_free", v)} /> This is a free event</label>
        </div>

        {/* shows */}
        <div className="rounded-xl border border-border bg-card p-5">
          <div className="flex items-center justify-between mb-3"><Label>Shows / dates</Label>
            <Button size="sm" variant="outline" onClick={() => set("shows", [...shows, { date: "", time: "19:00" }])}><Plus size={14} className="mr-1" /> Add show</Button></div>
          {shows.map((s, i) => (
            <div key={i} className="flex gap-2 mb-2">
              <Input type="date" value={s.date || ""} onChange={(e) => { const n = [...shows]; n[i] = { ...s, date: e.target.value }; set("shows", n); }} data-testid={`show-date-${i}`} />
              <Input type="time" value={s.time || ""} onChange={(e) => { const n = [...shows]; n[i] = { ...s, time: e.target.value }; set("shows", n); }} className="w-32" />
              {shows.length > 1 && <button onClick={() => set("shows", shows.filter((_, j) => j !== i))} className="text-destructive px-2"><Trash size={16} /></button>}
            </div>
          ))}
        </div>

        {/* ticket categories */}
        <div className="rounded-xl border border-border bg-card p-5">
          <div className="flex items-center justify-between mb-3"><Label>Ticket categories</Label>
            <Button size="sm" variant="outline" onClick={() => set("ticket_categories", [...cats, { name: "", type: "Regular", price: 0, quantity: 100 }])} data-testid="add-category"><Plus size={14} className="mr-1" /> Add</Button></div>
          {cats.map((c, i) => (
            <div key={i} className="grid grid-cols-12 gap-2 mb-2 items-center">
              <Input className="col-span-4" placeholder="Name" value={c.name} onChange={(e) => { const n = [...cats]; n[i] = { ...c, name: e.target.value }; set("ticket_categories", n); }} data-testid={`cat-name-${i}`} />
              <div className="col-span-3">
                <Select value={c.type} onValueChange={(v) => { const n = [...cats]; n[i] = { ...c, type: v }; set("ticket_categories", n); }}>
                  <SelectTrigger className="h-10"><SelectValue /></SelectTrigger><SelectContent>{TYPES.map((t) => <SelectItem key={t} value={t}>{t}</SelectItem>)}</SelectContent></Select>
              </div>
              <Input className="col-span-2" type="number" placeholder="₹" value={c.price} onChange={(e) => { const n = [...cats]; n[i] = { ...c, price: +e.target.value }; set("ticket_categories", n); }} data-testid={`cat-price-${i}`} />
              <Input className="col-span-2" type="number" placeholder="Qty" value={c.quantity} onChange={(e) => { const n = [...cats]; n[i] = { ...c, quantity: +e.target.value }; set("ticket_categories", n); }} data-testid={`cat-qty-${i}`} />
              {cats.length > 1 && <button onClick={() => set("ticket_categories", cats.filter((_, j) => j !== i))} className="col-span-1 text-destructive"><Trash size={16} /></button>}
            </div>
          ))}
        </div>

        <div className="rounded-xl border border-border bg-card p-5 space-y-4">
          <div><Label className="mb-1.5 block">Highlights (comma separated)</Label><Input value={Array.isArray(ev.highlights) ? ev.highlights.join(", ") : ev.highlights} onChange={(e) => set("highlights", e.target.value.split(","))} /></div>
          <div><Label className="mb-1.5 block">Tags (comma separated)</Label><Input value={Array.isArray(ev.tags) ? ev.tags.join(", ") : ev.tags} onChange={(e) => set("tags", e.target.value.split(","))} /></div>
          <div><Label className="mb-1.5 block">Terms</Label><Textarea value={ev.terms || ""} onChange={(e) => set("terms", e.target.value)} rows={2} /></div>
        </div>
      </div>

      <div className="sticky bottom-0 -mx-4 md:mx-0 mt-6 p-4 glass border-t border-border flex gap-2 justify-end">
        <Button variant="outline" onClick={save} disabled={saving} className="rounded-full" data-testid="save-draft"><FloppyDisk className="mr-1.5" /> Save draft</Button>
        {id && <Button variant="outline" asChild className="rounded-full"><a href={`/events/${id}`} target="_blank" rel="noreferrer"><Eye className="mr-1.5" /> Preview</a></Button>}
        {id && <Button onClick={publish} disabled={saving} className="rounded-full" data-testid="publish-event"><UploadSimple className="mr-1.5" /> Publish</Button>}
      </div>
    </div>
  );
}
