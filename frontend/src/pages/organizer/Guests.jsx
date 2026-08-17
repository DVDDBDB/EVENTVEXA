import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Users, Plus, Trash, PaperPlaneTilt, Copy, Sparkle, ChartBar, ClipboardText, UploadSimple } from "@phosphor-icons/react";
import { PageLoader, EmptyState, StatusBadge } from "../../components/shared";
import { Button } from "../../components/ui/button";
import { Input } from "../../components/ui/input";
import { Label } from "../../components/ui/label";
import { Textarea } from "../../components/ui/textarea";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "../../components/ui/select";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogFooter } from "../../components/ui/dialog";
import { toast } from "sonner";
import api, { apiErr } from "../../lib/api";

const RESP_LABEL = { attending: "Attending", maybe: "Maybe", not_sure: "Not sure", not_attending: "Not attending", confirmed: "Confirmed", declined: "Declined" };
const PRIVATE_MODES = ["rsvp", "invite_only"];

export default function Guests() {
  const [events, setEvents] = useState([]);
  const [eventId, setEventId] = useState("");
  const [loading, setLoading] = useState(true);
  const [tab, setTab] = useState("list");
  const [guests, setGuests] = useState([]);
  const [analytics, setAnalytics] = useState(null);
  const [questions, setQuestions] = useState([]);
  const [template, setTemplate] = useState({ subject: "", message: "" });
  const [addOpen, setAddOpen] = useState(false);
  const [single, setSingle] = useState({ name: "", email: "", mobile: "" });
  const [bulk, setBulk] = useState("");
  const [busy, setBusy] = useState(false);
  const [aiBusy, setAiBusy] = useState(false);

  useEffect(() => {
    api.get("/organizer/events").then((r) => {
      setEvents(r.data.events);
      const priv = r.data.events.find((e) => (e.occurrences || []).some((o) => PRIVATE_MODES.includes(o.mode)));
      setEventId((priv || r.data.events[0])?.id || "");
    }).finally(() => setLoading(false));
  }, []);

  const curEvent = events.find((e) => e.id === eventId);
  const eventMode = (curEvent?.occurrences || [])[0]?.mode;

  const loadAll = () => {
    if (!eventId) return;
    api.get(`/organizer/events/${eventId}/guests`).then((r) => setGuests(r.data.guests));
    api.get(`/organizer/events/${eventId}/rsvp-analytics`).then((r) => setAnalytics(r.data)).catch(() => setAnalytics(null));
    api.get(`/organizer/events/${eventId}`).then((r) => {
      setQuestions(r.data.rsvp_questions || []);
      setTemplate(r.data.invitation_template || { subject: "", message: "" });
    });
  };
  useEffect(() => { loadAll(); }, [eventId]); // eslint-disable-line

  const rsvpLink = (t) => `${window.location.origin}/rsvp/${t}`;

  const addSingle = async () => {
    if (!single.name.trim()) { toast.error("Enter guest name."); return; }
    setBusy(true);
    try {
      const { data } = await api.post(`/organizer/events/${eventId}/guests`, { guests: [single] });
      toast[data.added_count ? "success" : "info"](data.added_count ? "Guest added." : "Duplicate — guest already exists.");
      setSingle({ name: "", email: "", mobile: "" }); setAddOpen(false); loadAll();
    } catch (e) { toast.error(apiErr(e)); } finally { setBusy(false); }
  };

  const importBulk = async () => {
    const rows = bulk.split("\n").map((l) => l.trim()).filter(Boolean).map((l) => {
      const parts = l.split(/[,\t]/).map((p) => p.trim());
      const name = parts[0];
      const contact = parts[1] || "";
      return contact.includes("@") ? { name, email: contact } : { name, mobile: contact };
    }).filter((g) => g.name);
    if (!rows.length) { toast.error("Add at least one guest (Name, email/mobile per line)."); return; }
    setBusy(true);
    try {
      const { data } = await api.post(`/organizer/events/${eventId}/guests`, { guests: rows });
      toast.success(`${data.added_count} added${data.skipped_duplicates ? `, ${data.skipped_duplicates} duplicate(s) skipped` : ""}.`);
      setBulk(""); setAddOpen(false); loadAll();
    } catch (e) { toast.error(apiErr(e)); } finally { setBusy(false); }
  };

  const sendAll = async () => {
    setBusy(true);
    try { const { data } = await api.post(`/organizer/events/${eventId}/guests/send`, {}); toast.success(data.message); loadAll(); }
    catch (e) { toast.error(apiErr(e)); } finally { setBusy(false); }
  };
  const sendOne = async (gid) => {
    try { const { data } = await api.post(`/organizer/events/${eventId}/guests/send`, { guest_ids: [gid] }); toast.success(data.message); loadAll(); }
    catch (e) { toast.error(apiErr(e)); }
  };
  const removeGuest = async (gid) => {
    try { await api.delete(`/organizer/guests/${gid}`); toast.success("Guest removed."); loadAll(); }
    catch (e) { toast.error(apiErr(e)); }
  };

  const aiQuestions = async () => {
    setAiBusy(true);
    try { const { data } = await api.post(`/organizer/events/${eventId}/ai/rsvp-questions`); setQuestions(data.questions || []); toast.success("AI suggested RSVP questions."); }
    catch (e) { toast.error(apiErr(e)); } finally { setAiBusy(false); }
  };
  const aiInvitation = async () => {
    setAiBusy(true);
    try { const { data } = await api.post(`/organizer/events/${eventId}/ai/invitation`, { tone: "warm" }); setTemplate({ subject: data.subject, message: data.message }); toast.success("AI drafted an invitation."); }
    catch (e) { toast.error(apiErr(e)); } finally { setAiBusy(false); }
  };
  const saveConfig = async () => {
    setBusy(true);
    try { await api.put(`/organizer/events/${eventId}/rsvp-config`, { rsvp_questions: questions, invitation_template: template }); toast.success("RSVP settings saved."); loadAll(); }
    catch (e) { toast.error(apiErr(e)); } finally { setBusy(false); }
  };

  const setQ = (i, patch) => setQuestions((qs) => qs.map((q, j) => (j === i ? { ...q, ...patch } : q)));
  const addQ = () => setQuestions((qs) => [...qs, { id: `q_${Date.now()}`, label: "", type: "text", options: [], required: false }]);
  const removeQ = (i) => setQuestions((qs) => qs.filter((_, j) => j !== i));

  if (loading) return <PageLoader />;

  return (
    <div className="max-w-4xl">
      <div className="overline mb-1">Private events</div>
      <h1 className="font-heading text-3xl md:text-4xl font-semibold tracking-tight mb-6">Guests & RSVP</h1>

      {events.length === 0 ? (
        <EmptyState icon={Users} title="No events yet" subtitle="Create an RSVP or invite-only event to manage guests."
          action={<Button asChild className="rounded-full"><Link to="/organizer/events/new">Create event</Link></Button>} testid="no-events-guests" />
      ) : (
        <>
          <div className="w-full sm:w-72 mb-5">
            <Label className="mb-1.5 block">Event</Label>
            <Select value={eventId} onValueChange={setEventId}>
              <SelectTrigger data-testid="guests-event-select"><SelectValue placeholder="Select event" /></SelectTrigger>
              <SelectContent>{events.map((e) => <SelectItem key={e.id} value={e.id}>{e.title}</SelectItem>)}</SelectContent>
            </Select>
            {eventMode && <p className="text-xs text-muted-foreground mt-1.5">This event is <span className="font-semibold capitalize">{eventMode.replace("_", " ")}</span>.</p>}
          </div>

          <div className="flex gap-2 mb-6 p-1 rounded-full bg-muted w-fit">
            {[["list", "Guest list", Users], ["form", "RSVP form", ClipboardText], ["analytics", "Analytics", ChartBar]].map(([v, l, Icon]) => (
              <button key={v} onClick={() => setTab(v)} data-testid={`guests-tab-${v}`}
                className={`inline-flex items-center gap-1.5 px-4 h-9 rounded-full text-sm font-semibold transition-colors ${tab === v ? "bg-foreground text-background" : "text-muted-foreground"}`}>
                <Icon size={15} /> {l}
              </button>
            ))}
          </div>

          {tab === "list" && (
            <div>
              <div className="flex justify-between items-center mb-4">
                <p className="text-sm text-muted-foreground">{guests.length} guest(s) · unique response links auto-generated</p>
                <div className="flex gap-2">
                  <Button variant="outline" className="rounded-full" onClick={sendAll} disabled={busy || !guests.length} data-testid="send-all-btn"><PaperPlaneTilt className="mr-1.5" /> Send all</Button>
                  <Button className="rounded-full" onClick={() => setAddOpen(true)} data-testid="add-guest-btn"><Plus className="mr-1.5" /> Add guests</Button>
                </div>
              </div>
              {guests.length === 0 ? (
                <EmptyState icon={Users} title="No guests yet" subtitle="Add guests individually or import a list." testid="no-guests" />
              ) : (
                <div className="space-y-2">
                  {guests.map((g) => (
                    <div key={g.id} className="flex items-center justify-between p-3 rounded-xl border border-border bg-card" data-testid={`guest-${g.id}`}>
                      <div className="min-w-0">
                        <div className="font-medium text-sm truncate">{g.name}</div>
                        <div className="text-xs text-muted-foreground truncate">{g.email || g.mobile || "no contact"}</div>
                      </div>
                      <div className="flex items-center gap-2 shrink-0">
                        {g.response ? <StatusBadge status={g.response.status === "attending" || g.response.status === "confirmed" ? "confirmed" : g.response.status === "not_attending" || g.response.status === "declined" ? "rejected" : "pending"} />
                          : <span className="text-xs text-muted-foreground capitalize">{g.invite_status}</span>}
                        <button onClick={() => { navigator.clipboard.writeText(rsvpLink(g.token)); toast.success("RSVP link copied."); }} className="text-primary" data-testid={`copy-rsvp-${g.id}`}><Copy size={15} /></button>
                        <button onClick={() => sendOne(g.id)} className="text-muted-foreground hover:text-foreground" data-testid={`send-guest-${g.id}`}><PaperPlaneTilt size={15} /></button>
                        <button onClick={() => removeGuest(g.id)} className="text-destructive" data-testid={`del-guest-${g.id}`}><Trash size={15} /></button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {tab === "form" && (
            <div className="space-y-6">
              <div className="rounded-xl border border-border bg-card p-5">
                <div className="flex items-center justify-between mb-3">
                  <h2 className="font-heading text-lg font-semibold">Invitation message</h2>
                  <Button size="sm" variant="outline" className="rounded-full border-primary/30 text-primary" onClick={aiInvitation} disabled={aiBusy} data-testid="ai-invitation-btn"><Sparkle weight="fill" className="mr-1.5" size={14} /> AI write</Button>
                </div>
                <div className="space-y-3">
                  <div><Label>Subject</Label><Input value={template.subject || ""} onChange={(e) => setTemplate({ ...template, subject: e.target.value })} className="mt-1.5" data-testid="invite-subject" /></div>
                  <div><Label>Message</Label><Textarea value={template.message || ""} onChange={(e) => setTemplate({ ...template, message: e.target.value })} rows={3} className="mt-1.5" placeholder="Use {name} for the guest's name" data-testid="invite-message" /></div>
                </div>
              </div>

              <div className="rounded-xl border border-border bg-card p-5">
                <div className="flex items-center justify-between mb-3">
                  <h2 className="font-heading text-lg font-semibold">RSVP questions</h2>
                  <div className="flex gap-2">
                    <Button size="sm" variant="outline" className="rounded-full border-primary/30 text-primary" onClick={aiQuestions} disabled={aiBusy} data-testid="ai-questions-btn"><Sparkle weight="fill" className="mr-1.5" size={14} /> AI suggest</Button>
                    <Button size="sm" variant="outline" className="rounded-full" onClick={addQ} data-testid="add-question-btn"><Plus size={14} className="mr-1" /> Add</Button>
                  </div>
                </div>
                {questions.length === 0 ? <p className="text-sm text-muted-foreground">No questions yet. Add one or let AI suggest.</p> : (
                  <div className="space-y-3">
                    {questions.map((q, i) => (
                      <div key={q.id || i} className="rounded-lg border border-border p-3 space-y-2" data-testid={`question-${i}`}>
                        <div className="flex gap-2">
                          <Input value={q.label} onChange={(e) => setQ(i, { label: e.target.value })} placeholder="Question" data-testid={`q-label-${i}`} />
                          <Select value={q.type} onValueChange={(v) => setQ(i, { type: v })}>
                            <SelectTrigger className="w-32 shrink-0" data-testid={`q-type-${i}`}><SelectValue /></SelectTrigger>
                            <SelectContent>
                              <SelectItem value="text">Text</SelectItem>
                              <SelectItem value="number">Number</SelectItem>
                              <SelectItem value="select">Choice</SelectItem>
                              <SelectItem value="boolean">Yes/No</SelectItem>
                            </SelectContent>
                          </Select>
                          <button onClick={() => removeQ(i)} className="text-destructive px-1"><Trash size={16} /></button>
                        </div>
                        {q.type === "select" && (
                          <Input value={(q.options || []).join(", ")} onChange={(e) => setQ(i, { options: e.target.value.split(",").map((s) => s.trim()).filter(Boolean) })} placeholder="Options, comma separated" data-testid={`q-options-${i}`} />
                        )}
                        <label className="flex items-center gap-2 text-xs text-muted-foreground"><input type="checkbox" checked={!!q.required} onChange={(e) => setQ(i, { required: e.target.checked })} /> Required</label>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              <Button onClick={saveConfig} disabled={busy} className="rounded-full" data-testid="save-rsvp-config">Save RSVP settings</Button>
            </div>
          )}

          {tab === "analytics" && (
            analytics ? (
              <div className="space-y-5" data-testid="rsvp-analytics">
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                  <Metric label="Invited" value={analytics.invited} />
                  <Metric label="Responded" value={analytics.responded} />
                  <Metric label="No response" value={analytics.no_response} />
                  <Metric label="Expected attendance" value={analytics.expected_attendance} accent />
                </div>
                <div className="rounded-xl border border-border bg-card p-5">
                  <h3 className="font-heading font-semibold mb-3">Responses</h3>
                  <div className="flex flex-wrap gap-2">
                    {Object.entries(analytics.by_status || {}).filter(([, v]) => v > 0).map(([k, v]) => (
                      <span key={k} className="px-3 py-1.5 rounded-full bg-muted text-sm font-medium">{RESP_LABEL[k] || k}: {v}</span>
                    ))}
                    {Object.values(analytics.by_status || {}).every((v) => v === 0) && <p className="text-sm text-muted-foreground">No responses yet.</p>}
                  </div>
                </div>
                {Object.keys(analytics.custom_answers || {}).length > 0 && (
                  <div className="rounded-xl border border-border bg-card p-5">
                    <h3 className="font-heading font-semibold mb-3">Answer breakdown</h3>
                    <div className="space-y-3">
                      {Object.entries(analytics.custom_answers).map(([k, dist]) => (
                        <div key={k}>
                          <div className="text-sm font-medium capitalize mb-1">{k.replace(/_/g, " ")}</div>
                          <div className="flex flex-wrap gap-2">
                            {Object.entries(dist).map(([val, cnt]) => <span key={val} className="px-2.5 py-1 rounded-full bg-muted text-xs">{val}: {cnt}</span>)}
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            ) : <p className="text-sm text-muted-foreground">No analytics available.</p>
          )}
        </>
      )}

      <Dialog open={addOpen} onOpenChange={setAddOpen}>
        <DialogContent className="max-w-md" data-testid="add-guest-dialog">
          <DialogHeader><DialogTitle>Add guests</DialogTitle></DialogHeader>
          <div className="space-y-4">
            <div className="rounded-lg border border-border p-3 space-y-2">
              <div className="text-sm font-semibold">Single guest</div>
              <Input value={single.name} onChange={(e) => setSingle({ ...single, name: e.target.value })} placeholder="Name" data-testid="guest-name" />
              <Input value={single.email} onChange={(e) => setSingle({ ...single, email: e.target.value })} placeholder="Email (optional)" data-testid="guest-email" />
              <Input value={single.mobile} onChange={(e) => setSingle({ ...single, mobile: e.target.value })} placeholder="Mobile (optional)" data-testid="guest-mobile" />
              <Button onClick={addSingle} disabled={busy} className="w-full rounded-full" data-testid="submit-guest"><Plus className="mr-1.5" /> Add guest</Button>
            </div>
            <div className="rounded-lg border border-border p-3 space-y-2">
              <div className="text-sm font-semibold">Bulk import</div>
              <p className="text-xs text-muted-foreground">One per line: <span className="font-mono">Name, email or mobile</span>. Duplicates are auto-skipped.</p>
              <Textarea value={bulk} onChange={(e) => setBulk(e.target.value)} rows={4} placeholder={"Aisha, aisha@example.com\nRahul, +919800000002"} data-testid="bulk-guests" />
              <Button onClick={importBulk} disabled={busy} variant="outline" className="w-full rounded-full" data-testid="submit-bulk"><UploadSimple className="mr-1.5" /> Import list</Button>
            </div>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}

function Metric({ label, value, accent }) {
  return (
    <div className={`p-4 rounded-xl border ${accent ? "bg-foreground text-background border-foreground" : "bg-card border-border"}`}>
      <div className={`text-xs uppercase tracking-widest ${accent ? "text-background/60" : "text-muted-foreground"}`}>{label}</div>
      <div className="font-heading text-2xl font-semibold mt-1">{value ?? 0}</div>
    </div>
  );
}
