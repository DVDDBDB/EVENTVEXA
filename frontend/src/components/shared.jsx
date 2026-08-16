import React from "react";
import { CircleNotch, Ticket, ImageBroken } from "@phosphor-icons/react";

export function Logo({ dark = false, className = "" }) {
  return (
    <div className={`flex items-center gap-2 ${className}`}>
      <span className="grid place-items-center w-8 h-8 rounded-md bg-primary text-primary-foreground">
        <Ticket weight="fill" size={20} />
      </span>
      <span className={`font-heading font-bold text-xl tracking-tight ${dark ? "text-white" : "text-foreground"}`}>
        Eventra
      </span>
    </div>
  );
}

export function Spinner({ className = "" }) {
  return <CircleNotch className={`animate-spin ${className}`} />;
}

export function PageLoader({ label = "Loading" }) {
  return (
    <div className="w-full grid place-items-center py-24 text-muted-foreground" data-testid="page-loader">
      <div className="flex flex-col items-center gap-3">
        <Spinner className="w-7 h-7 text-primary" />
        <span className="overline">{label}</span>
      </div>
    </div>
  );
}

export function EmptyState({ icon: Icon, title, subtitle, action, testid }) {
  return (
    <div className="border border-dashed border-border rounded-lg p-10 text-center" data-testid={testid}>
      <div className="grid place-items-center w-12 h-12 mx-auto rounded-full bg-muted text-muted-foreground mb-4">
        {Icon ? <Icon size={24} /> : null}
      </div>
      <h3 className="font-heading text-lg font-semibold">{title}</h3>
      {subtitle && <p className="text-sm text-muted-foreground mt-1 max-w-sm mx-auto">{subtitle}</p>}
      {action && <div className="mt-5">{action}</div>}
    </div>
  );
}

const STATUS_STYLES = {
  approved: "bg-emerald-100 text-emerald-800", active: "bg-emerald-100 text-emerald-800",
  published: "bg-emerald-100 text-emerald-800", verified: "bg-emerald-100 text-emerald-800",
  paid: "bg-emerald-100 text-emerald-800", confirmed: "bg-emerald-100 text-emerald-800",
  pending: "bg-amber-100 text-amber-800", admin_approval_pending: "bg-amber-100 text-amber-800",
  agreement_pending: "bg-amber-100 text-amber-800", verification_pending: "bg-amber-100 text-amber-800",
  pending_verification: "bg-amber-100 text-amber-800", draft: "bg-zinc-100 text-zinc-700",
  incomplete: "bg-zinc-100 text-zinc-700", unpublished: "bg-zinc-100 text-zinc-700",
  rejected: "bg-red-100 text-red-700", blocked: "bg-red-100 text-red-700", cancelled: "bg-red-100 text-red-700",
  refunded: "bg-blue-100 text-blue-700", suspended: "bg-orange-100 text-orange-800",
  correction_required: "bg-orange-100 text-orange-800",
};

export function StatusBadge({ status }) {
  const key = (status || "").toLowerCase();
  const cls = STATUS_STYLES[key] || "bg-muted text-muted-foreground";
  const label = (status || "—").replace(/_/g, " ");
  return (
    <span className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-semibold capitalize ${cls}`}>
      {label}
    </span>
  );
}

export function SmartImage({ src, alt, ratio = "video", className = "", rounded = "rounded-lg" }) {
  const [err, setErr] = React.useState(false);
  const ratios = { video: "aspect-video", poster: "aspect-[4/5]", square: "aspect-square", wide: "aspect-[21/9]" };
  return (
    <div className={`relative overflow-hidden bg-muted ${ratios[ratio] || ratios.video} ${rounded} ${className}`}>
      {!err && src ? (
        <img src={src} alt={alt} loading="lazy"
          onError={() => setErr(true)}
          className="absolute inset-0 w-full h-full object-cover transition-transform duration-500 hover:scale-105" />
      ) : (
        <div className="absolute inset-0 grid place-items-center text-muted-foreground">
          <ImageBroken size={28} />
        </div>
      )}
    </div>
  );
}

export function SectionHeader({ overline, title, action }) {
  return (
    <div className="flex items-end justify-between gap-4 mb-5">
      <div>
        {overline && <div className="overline mb-1">{overline}</div>}
        <h2 className="font-heading text-2xl md:text-3xl font-semibold tracking-tight">{title}</h2>
      </div>
      {action}
    </div>
  );
}

export function Stat({ label, value, accent = false }) {
  return (
    <div className={`p-5 rounded-lg border ${accent ? "bg-foreground text-background border-foreground" : "bg-card border-border"}`}>
      <div className={`text-xs uppercase tracking-widest ${accent ? "text-background/60" : "text-muted-foreground"}`}>{label}</div>
      <div className="font-heading text-2xl md:text-3xl font-semibold mt-1 tracking-tight">{value}</div>
    </div>
  );
}
