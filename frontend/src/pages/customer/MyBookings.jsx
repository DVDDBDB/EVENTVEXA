import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Receipt, Ticket as TicketIcon } from "@phosphor-icons/react";
import { PageLoader, EmptyState, StatusBadge, SmartImage } from "../../components/shared";
import { Tabs, TabsList, TabsTrigger } from "../../components/ui/tabs";
import { Button } from "../../components/ui/button";
import api, { money } from "../../lib/api";

const TABS = [["upcoming", "Upcoming"], ["completed", "Completed"], ["cancelled", "Cancelled"], ["refunded", "Refunded"]];

export default function MyBookings() {
  const [bookings, setBookings] = useState([]);
  const [loading, setLoading] = useState(true);
  const [tab, setTab] = useState("upcoming");

  useEffect(() => {
    api.get("/bookings").then((r) => setBookings(r.data.bookings)).finally(() => setLoading(false));
  }, []);

  const filtered = bookings.filter((b) => b.group === tab);

  return (
    <div className="mx-auto max-w-4xl px-4 md:px-6 py-8">
      <div className="overline mb-1">Your activity</div>
      <h1 className="font-heading text-3xl md:text-4xl font-semibold tracking-tight mb-6">My Bookings</h1>
      <Tabs value={tab} onValueChange={setTab}>
        <TabsList className="mb-6 flex-wrap h-auto">
          {TABS.map(([v, l]) => <TabsTrigger key={v} value={v} data-testid={`tab-${v}`}>{l}</TabsTrigger>)}
        </TabsList>
      </Tabs>
      {loading ? <PageLoader /> : filtered.length === 0 ? (
        <EmptyState icon={Receipt} title={`No ${tab} bookings`} subtitle="When you book an event it will appear here."
          action={<Button asChild className="rounded-full"><Link to="/discover">Explore events</Link></Button>} testid="no-bookings" />
      ) : (
        <div className="space-y-4">
          {filtered.map((b) => (
            <Link key={b.id} to={`/bookings/${b.id}`} data-testid={`booking-${b.id}`}
              className="flex gap-4 p-3 rounded-xl border border-border bg-card card-lift">
              <div className="w-24 sm:w-32 shrink-0"><SmartImage src={b.event_banner} alt={b.event_title} ratio="video" /></div>
              <div className="flex-1 min-w-0 py-1">
                <div className="flex items-start justify-between gap-2">
                  <h3 className="font-heading font-semibold text-lg tracking-tight truncate">{b.event_title}</h3>
                  <StatusBadge status={b.status} />
                </div>
                <div className="text-sm text-muted-foreground mt-1">{b.show_date} · {b.city}</div>
                <div className="mt-2 flex items-center justify-between">
                  <span className="text-sm inline-flex items-center gap-1.5"><TicketIcon size={15} /> {b.ticket_count} ticket(s)</span>
                  <span className="font-semibold">{money(b.total)}</span>
                </div>
              </div>
            </Link>
          ))}
        </div>
      )}
    </div>
  );
}
