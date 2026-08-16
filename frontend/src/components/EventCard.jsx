import React from "react";
import { Link } from "react-router-dom";
import { MapPin, CalendarBlank, Fire } from "@phosphor-icons/react";
import { SmartImage } from "./shared";
import { money } from "../lib/api";

function fmtDate(d) {
  if (!d) return "Date TBA";
  try {
    return new Date(d).toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" });
  } catch { return d; }
}

export default function EventCard({ event, ratio = "poster", featured = false }) {
  return (
    <Link to={`/events/${event.id}`} data-testid={`event-card-${event.id}`}
      className="group block card-lift">
      <div className="relative">
        <SmartImage src={event.banner} alt={event.title} ratio={featured ? "video" : ratio} />
        {event.is_featured && (
          <span className="absolute top-3 left-3 z-[2] inline-flex items-center gap-1 px-2.5 py-1 rounded-full glass-dark text-white text-xs font-semibold">
            <Fire weight="fill" size={13} className="text-primary" /> Featured
          </span>
        )}
        <span className="absolute top-3 right-3 z-[2] px-2.5 py-1 rounded-full bg-background/90 text-foreground text-xs font-semibold capitalize">
          {event.genre}
        </span>
      </div>
      <div className="pt-3">
        <h3 className="font-heading font-semibold text-base md:text-lg tracking-tight leading-snug line-clamp-2 group-hover:text-primary transition-colors">
          {event.title}
        </h3>
        <div className="mt-1.5 flex items-center gap-3 text-xs text-muted-foreground">
          <span className="inline-flex items-center gap-1"><CalendarBlank size={13} /> {fmtDate(event.date)}</span>
          <span className="inline-flex items-center gap-1 truncate"><MapPin size={13} /> {event.city}</span>
        </div>
        <div className="mt-2 text-sm">
          {event.is_free ? (
            <span className="font-semibold text-emerald-700">Free</span>
          ) : (
            <span className="font-semibold">{money(event.min_price)} <span className="text-muted-foreground font-normal text-xs">onwards</span></span>
          )}
        </div>
      </div>
    </Link>
  );
}
