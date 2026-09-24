import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Ticket as TicketIcon, ShareNetwork, LinkSimple, MapPin, CalendarBlank, Clock, ShieldCheck, X } from "@phosphor-icons/react";
import { PageLoader, EmptyState, StatusBadge } from "../../components/shared";
import { Button } from "../../components/ui/button";
import { Dialog, DialogContent } from "../../components/ui/dialog";
import { toast } from "sonner";
import api from "../../lib/api";

function fmtDate(d) {
  if (!d) return "TBA";
  try { return new Date(d).toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" }); }
  catch { return d; }
}

export default function Tickets() {
  const [tickets, setTickets] = useState([]);
  const [loading, setLoading] = useState(true);
  const [active, setActive] = useState(null);

  useEffect(() => { api.get("/tickets").then((r) => setTickets(r.data.tickets)).finally(() => setLoading(false)); }, []);

  const shareLink = (t) => `${window.location.origin}/t/${t.share_token}`;

  const nativeShare = async (t) => {
    const url = shareLink(t);
    const data = { title: `${t.event_title} — EventVexa Ticket`, text: `My ticket for ${t.event_title} (${t.category})`, url };
    try {
      if (navigator.share) { await navigator.share(data); }
      else { await navigator.clipboard.writeText(url); toast.success("Ticket link copied to clipboard."); }
    } catch { /* user cancelled */ }
  };

  const copyLink = async (t) => {
    try { await navigator.clipboard.writeText(shareLink(t)); toast.success("Secure ticket link copied."); }
    catch { toast.error("Couldn't copy link."); }
  };

  return (
    <div className="mx-auto max-w-5xl px-4 md:px-6 py-8">
      <div className="overline mb-1">Scan at the gate</div>
      <h1 className="font-heading text-3xl md:text-4xl font-semibold tracking-tight mb-6">My Tickets</h1>
      {loading ? <PageLoader /> : tickets.length === 0 ? (
        <EmptyState icon={TicketIcon} title="No tickets yet" subtitle="Book an event to get your QR M-tickets."
          action={<Button asChild className="rounded-full"><Link to="/discover">Explore events</Link></Button>} testid="no-tickets" />
      ) : (
        <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-5">
          {tickets.map((t) => (
            <div key={t.id} data-testid={`mticket-${t.id}`} className="rounded-xl border border-border bg-card overflow-hidden card-lift">
              <div className="bg-foreground text-background p-4">
                <div className="text-xs uppercase tracking-widest text-background/60">{t.category}</div>
                <div className="font-heading font-semibold text-lg tracking-tight truncate">{t.event_title}</div>
                <div className="text-xs text-background/70 mt-0.5">{fmtDate(t.show_date)} · {t.city}</div>
              </div>
              <button onClick={() => setActive(t)} data-testid={`open-ticket-${t.id}`} className="w-full p-5 grid place-items-center hover:bg-muted/40 transition-colors">
                <img src={t.qr} alt="QR" className="w-36 h-36" />
                <div className="font-mono text-sm mt-2">{t.code}</div>
                <div className="mt-2"><StatusBadge status={t.checked_in ? "verified" : t.status} /></div>
                <div className="mt-2 text-xs text-primary font-semibold">Tap to open & share</div>
              </button>
            </div>
          ))}
        </div>
      )}

      <Dialog open={!!active} onOpenChange={(v) => !v && setActive(null)}>
        <DialogContent className="max-w-sm p-0 overflow-hidden gap-0" data-testid="ticket-modal">
          {active && (
            <div>
              <div className="bg-foreground text-background p-5 relative">
                <div className="text-xs uppercase tracking-widest text-primary font-bold">{active.category}</div>
                <div className="font-heading text-xl font-semibold tracking-tight mt-0.5 pr-6">{active.event_title}</div>
                <div className="text-sm text-background/70 mt-1">{active.occurrence_label}</div>
              </div>
              <div className="p-6 grid place-items-center bg-white">
                <img src={active.qr} alt="QR ticket" className="w-60 h-60" data-testid="ticket-fullscreen-qr" />
                <div className="font-mono text-base mt-3 tracking-wide">{active.code}</div>
                <div className="mt-2"><StatusBadge status={active.checked_in ? "verified" : active.status} /></div>
              </div>
              <div className="px-6 pb-4 space-y-2 text-sm">
                <div className="flex items-center gap-2 text-muted-foreground"><CalendarBlank size={15} className="text-primary" /> {fmtDate(active.show_date)}</div>
                <div className="flex items-center gap-2 text-muted-foreground"><Clock size={15} className="text-primary" /> {active.show_time || "TBA"}</div>
                <div className="flex items-center gap-2 text-muted-foreground"><MapPin size={15} className="text-primary" /> {active.venue}, {active.city}</div>
                {active.access_checkpoints?.length > 0 && (
                  <div className="pt-2">
                    <div className="text-xs uppercase tracking-widest text-muted-foreground mb-1.5 flex items-center gap-1"><ShieldCheck size={13} /> Access</div>
                    <div className="flex flex-wrap gap-1.5">
                      {active.access_checkpoints.map((c, i) => (
                        <span key={i} className="px-2.5 py-1 rounded-full bg-emerald-100 text-emerald-800 text-xs font-semibold">{c}</span>
                      ))}
                    </div>
                  </div>
                )}
              </div>
              <div className="p-4 border-t border-border flex gap-2">
                <Button onClick={() => nativeShare(active)} className="flex-1 rounded-full" data-testid="ticket-share-btn">
                  <ShareNetwork className="mr-1.5" /> Share
                </Button>
                <Button variant="outline" onClick={() => copyLink(active)} className="flex-1 rounded-full" data-testid="ticket-copy-link">
                  <LinkSimple className="mr-1.5" /> Copy link
                </Button>
              </div>
            </div>
          )}
        </DialogContent>
      </Dialog>
    </div>
  );
}
