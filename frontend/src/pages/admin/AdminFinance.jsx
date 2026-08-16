import React, { useEffect, useState } from "react";
import { PageLoader, StatusBadge } from "../../components/shared";
import { Tabs, TabsList, TabsTrigger, TabsContent } from "../../components/ui/tabs";
import api, { money } from "../../lib/api";

export default function AdminFinance() {
  const [bookings, setBookings] = useState([]);
  const [invoices, setInvoices] = useState([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    Promise.all([api.get("/admin/bookings"), api.get("/admin/invoices")])
      .then(([b, i]) => { setBookings(b.data.bookings); setInvoices(i.data.invoices); }).finally(() => setLoading(false));
  }, []);

  if (loading) return <PageLoader />;

  return (
    <div>
      <div className="overline mb-1">Money</div>
      <h1 className="font-heading text-3xl md:text-4xl font-semibold tracking-tight mb-6">Finance</h1>
      <Tabs defaultValue="bookings">
        <TabsList className="mb-6"><TabsTrigger value="bookings">Bookings ({bookings.length})</TabsTrigger><TabsTrigger value="invoices">Invoices ({invoices.length})</TabsTrigger></TabsList>

        <TabsContent value="bookings">
          <div className="rounded-xl border border-border bg-card divide-y divide-border">
            {bookings.map((b) => (
              <div key={b.id} className="flex items-center justify-between p-4">
                <div><div className="font-medium">{b.event_title}</div><div className="text-xs text-muted-foreground">{b.invoice_number} · {new Date(b.created_at).toLocaleDateString("en-IN")}</div></div>
                <div className="flex items-center gap-3"><span className="font-semibold">{money(b.total)}</span><StatusBadge status={b.status} /></div>
              </div>
            ))}
            {bookings.length === 0 && <div className="p-8 text-center text-sm text-muted-foreground">No bookings yet.</div>}
          </div>
        </TabsContent>

        <TabsContent value="invoices">
          <div className="rounded-xl border border-border bg-card divide-y divide-border">
            {invoices.map((i) => (
              <div key={i.id} className="flex items-center justify-between p-4">
                <div><div className="font-mono text-sm">{i.invoice_number}</div><div className="text-xs text-muted-foreground capitalize">{i.type} · {i.buyer?.name}</div></div>
                <div className="flex items-center gap-3"><span className="font-semibold">{money(i.total)}</span><StatusBadge status={i.status} /></div>
              </div>
            ))}
            {invoices.length === 0 && <div className="p-8 text-center text-sm text-muted-foreground">No invoices yet.</div>}
          </div>
        </TabsContent>
      </Tabs>
    </div>
  );
}
