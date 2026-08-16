import React, { useEffect, useState } from "react";
import { BarChart, Bar, XAxis, YAxis, ResponsiveContainer, Tooltip, Cell } from "recharts";
import { ChartBar, Robot } from "@phosphor-icons/react";
import { Link } from "react-router-dom";
import { PageLoader, Stat, EmptyState } from "../../components/shared";
import { Button } from "../../components/ui/button";
import api, { money } from "../../lib/api";

const COLORS = ["#E63946", "#1D3557", "#2A9D8F", "#F4A261", "#457B9D"];

export default function Analytics() {
  const [a, setA] = useState(null);
  useEffect(() => { api.get("/organizer/analytics").then((r) => setA(r.data)); }, []);
  if (!a) return <PageLoader />;

  return (
    <div>
      <div className="flex items-center justify-between mb-6">
        <div><div className="overline mb-1">Insights</div><h1 className="font-heading text-3xl md:text-4xl font-semibold tracking-tight">Analytics</h1></div>
        <Button asChild variant="outline" className="rounded-full border-primary/30 text-primary"><Link to="/organizer/copilot"><Robot className="mr-1.5" /> Explain with AI</Link></Button>
      </div>

      <div className="grid grid-cols-2 lg:grid-cols-5 gap-4 mb-8">
        <Stat label="Revenue" value={money(a.revenue)} accent />
        <Stat label="Tickets Sold" value={a.tickets_sold} />
        <Stat label="Capacity %" value={`${a.capacity_pct}%`} />
        <Stat label="Refunds" value={a.refunds} />
        <Stat label="Check-ins" value={a.checkins} />
      </div>

      <div className="rounded-xl border border-border bg-card p-6">
        <h2 className="font-heading text-lg font-semibold mb-4">Ticket category performance</h2>
        {a.category_performance.length === 0 ? (
          <EmptyState icon={ChartBar} title="No sales yet" subtitle="Charts appear once tickets start selling." testid="no-analytics" />
        ) : (
          <div className="h-72">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={a.category_performance} margin={{ left: 10, right: 10 }}>
                <XAxis dataKey="name" tick={{ fontSize: 12 }} />
                <YAxis tick={{ fontSize: 12 }} />
                <Tooltip formatter={(v, k) => (k === "revenue" ? money(v) : v)} />
                <Bar dataKey="revenue" radius={[6, 6, 0, 0]}>
                  {a.category_performance.map((_, i) => <Cell key={i} fill={COLORS[i % COLORS.length]} />)}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        )}
      </div>
    </div>
  );
}
