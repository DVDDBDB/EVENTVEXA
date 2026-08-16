import React, { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { motion } from "framer-motion";
import { Sparkle, ArrowRight, Ticket, ChartLineUp, ShieldCheck, QrCode } from "@phosphor-icons/react";
import { Logo } from "../components/shared";
import { Button } from "../components/ui/button";
import EventCard from "../components/EventCard";
import api from "../lib/api";
import { useAuth } from "../context/AuthContext";
import { getSavedCity } from "../lib/useConfig";

export default function Landing() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const [events, setEvents] = useState([]);

  useEffect(() => {
    if (user) {
      navigate(user.role === "admin" ? "/admin" : user.role === "organizer" ? "/organizer" : "/discover", { replace: true });
    }
  }, [user, navigate]);

  useEffect(() => {
    api.get(`/events/discovery?city=${getSavedCity()}`).then((r) => {
      const merged = [...(r.data.featured || []), ...(r.data.trending || [])];
      const seen = new Set();
      const unique = merged.filter((e) => (seen.has(e.id) ? false : seen.add(e.id)));
      setEvents(unique.slice(0, 8));
    }).catch(() => {});
  }, []);

  return (
    <div className="min-h-screen bg-background">
      <header className="mx-auto max-w-7xl px-4 md:px-6 h-16 flex items-center justify-between">
        <Logo />
        <div className="flex items-center gap-2">
          <Button asChild variant="ghost" data-testid="landing-login"><Link to="/login">Log in</Link></Button>
          <Button asChild className="rounded-full" data-testid="landing-signup"><Link to="/login?mode=register">Get started</Link></Button>
        </div>
      </header>

      <section className="relative overflow-hidden grain">
        <div className="mx-auto max-w-7xl px-4 md:px-6 pt-14 pb-20 grid lg:grid-cols-12 gap-10 items-center">
          <div className="lg:col-span-6">
            <motion.div initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.6 }}>
              <span className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-primary/10 text-primary text-xs font-semibold mb-5">
                <Sparkle weight="fill" size={14} /> AI-first events platform
              </span>
              <h1 className="font-heading text-5xl md:text-6xl lg:text-7xl font-bold tracking-tighter leading-[0.95]">
                Discover events<br />you'll actually <span className="text-primary">love.</span>
              </h1>
              <p className="mt-6 text-lg text-muted-foreground max-w-md">
                Ask AI to find the perfect show, book in seconds, and get a secure QR ticket. For organizers — create, sell and grow with an AI copilot.
              </p>
              <div className="mt-8 flex flex-wrap gap-3">
                <Button asChild size="lg" className="rounded-full h-12 px-7" data-testid="hero-explore">
                  <Link to="/login">Explore events <ArrowRight className="ml-2" /></Link>
                </Button>
                <Button asChild size="lg" variant="outline" className="rounded-full h-12 px-7 border-foreground/20" data-testid="hero-organizer">
                  <Link to="/login?mode=register&role=organizer">Become an organizer</Link>
                </Button>
              </div>
              <div className="mt-10 flex flex-wrap gap-6 text-sm text-muted-foreground">
                {[[Ticket, "M-Tickets & QR"], [ChartLineUp, "AI analytics"], [ShieldCheck, "Secure KYC"], [QrCode, "Gate check-in"]].map(([Icon, l], i) => (
                  <span key={i} className="inline-flex items-center gap-2"><Icon size={18} className="text-primary" /> {l}</span>
                ))}
              </div>
            </motion.div>
          </div>
          <div className="lg:col-span-6 grid grid-cols-2 gap-4">
            {events.slice(0, 4).map((e, i) => (
              <motion.div key={e.id} initial={{ opacity: 0, y: 24 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.1 * i, duration: 0.5 }}
                className={i % 3 === 0 ? "translate-y-4" : ""}>
                <EventCard event={e} />
              </motion.div>
            ))}
          </div>
        </div>
      </section>

      {events.length > 0 && (
        <section className="mx-auto max-w-7xl px-4 md:px-6 pb-24">
          <div className="overline mb-1">Trending now</div>
          <h2 className="font-heading text-3xl font-semibold tracking-tight mb-6">Happening around you</h2>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-5">
            {events.slice(0, 8).map((e) => <EventCard key={e.id} event={e} />)}
          </div>
          <div className="mt-10 rounded-2xl bg-foreground text-background p-8 md:p-12 grain relative overflow-hidden">
            <div className="relative z-[2] max-w-xl">
              <h3 className="font-heading text-3xl md:text-4xl font-semibold tracking-tight">Ready to sell out your next event?</h3>
              <p className="text-background/70 mt-3">Onboard in minutes, publish with AI, and let the Organizer Copilot grow your sales.</p>
              <Button asChild size="lg" className="mt-6 rounded-full h-12 px-7" data-testid="cta-organizer">
                <Link to="/login?mode=register&role=organizer">Start organizing <ArrowRight className="ml-2" /></Link>
              </Button>
            </div>
          </div>
        </section>
      )}
    </div>
  );
}
