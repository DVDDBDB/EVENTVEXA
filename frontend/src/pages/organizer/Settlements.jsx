import React, { useEffect, useState } from "react";
import { Bank } from "@phosphor-icons/react";
import { PageLoader, EmptyState, StatusBadge, Stat } from "../../components/shared";
import api, { money } from "../../lib/api";

export default function Settlements() {
  const [data, setData] = useState(null);
  useEffect(() => { api.get("/organizer/settlements").then((r) => setData(r.data)); }, []);
  if (!data) return <PageLoader />;

  return (
    <div>
      <div className="overline mb-1">Finance</div>
      <h1 className="font-heading text-3xl md:text-4xl font-semibold tracking-tight mb-6">Settlements</h1>
      <div className="grid grid-cols-2 sm:grid-cols-3 gap-4 mb-8 max-w-xl">
        <Stat label="Total Settlement" value={money(data.total_settlement)} accent />
      </div>
      {data.settlements.length === 0 ? (
        <EmptyState icon={Bank} title="No settlements yet" subtitle="Settlements appear once your events start selling." testid="no-settlements" />
      ) : (
        <div className="rounded-xl border border-border bg-card overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-muted/50 text-left">
              <tr className="[&_th]:p-3 [&_th]:font-medium [&_th]:text-muted-foreground">
                <th>Event</th><th>Gross</th><th>Refunds</th><th>Gateway</th><th>Platform</th><th>Tax</th><th>Settlement</th><th>Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {data.settlements.map((s) => (
                <tr key={s.event_id} className="[&_td]:p-3" data-testid={`settlement-${s.event_id}`}>
                  <td className="font-medium">{s.event}</td>
                  <td>{money(s.gross)}</td>
                  <td className="text-destructive">−{money(s.refunds)}</td>
                  <td className="text-muted-foreground">−{money(s.gateway_charges)}</td>
                  <td className="text-muted-foreground">−{money(s.platform_charges)}</td>
                  <td className="text-muted-foreground">−{money(s.taxes)}</td>
                  <td className="font-semibold">{money(s.settlement)}</td>
                  <td><StatusBadge status={s.status} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="text-xs text-muted-foreground mt-4">Settlement = Gross − Refunds − Gateway − Platform − Taxes.</p>
    </div>
  );
}
