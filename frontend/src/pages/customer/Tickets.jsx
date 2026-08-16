import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Ticket as TicketIcon } from "@phosphor-icons/react";
import { PageLoader, EmptyState, StatusBadge } from "../../components/shared";
import { Button } from "../../components/ui/button";
import api from "../../lib/api";

export default function Tickets() {
  const [tickets, setTickets] = useState([]);
  const [loading, setLoading] = useState(true);
  useEffect(() => { api.get("/tickets").then((r) => setTickets(r.data.tickets)).finally(() => setLoading(false)); }, []);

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
            <div key={t.id} data-testid={`mticket-${t.id}`} className="rounded-xl border border-border bg-card overflow-hidden">
              <div className="bg-foreground text-background p-4">
                <div className="text-xs uppercase tracking-widest text-background/60">{t.category}</div>
                <div className="font-heading font-semibold text-lg tracking-tight truncate">{t.event_title}</div>
                <div className="text-xs text-background/70 mt-0.5">{t.show_date} · {t.city}</div>
              </div>
              <div className="p-5 grid place-items-center">
                <img src={t.qr} alt="QR" className="w-40 h-40" />
                <div className="font-mono text-sm mt-2">{t.code}</div>
                <div className="mt-2"><StatusBadge status={t.checked_in ? "verified" : t.status} /></div>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
