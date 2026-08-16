import React, { useEffect, useState, useCallback } from "react";
import { useParams, useNavigate, Link } from "react-router-dom";
import { MapPin, CalendarBlank, Clock, Minus, Plus, Ticket, ShieldCheck, ArrowLeft, Tag, Gift, CaretDown } from "@phosphor-icons/react";
import { PageLoader, SmartImage, StatusBadge } from "../../components/shared";
import { Button } from "../../components/ui/button";
import { Input } from "../../components/ui/input";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogTrigger, DialogFooter } from "../../components/ui/dialog";
import { Accordion, AccordionContent, AccordionItem, AccordionTrigger } from "../../components/ui/accordion";
import { Switch } from "../../components/ui/switch";
import { toast } from "sonner";
import api, { money, apiErr } from "../../lib/api";
import { useAuth } from "../../context/AuthContext";

function fmtDate(d) {
  if (!d) return "TBA";
  try { return new Date(d).toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long", year: "numeric" }); }
  catch { return d; }
}

export default function EventDetail() {
  const { id } = useParams();
  const navigate = useNavigate();
  const { user } = useAuth();
  const [event, setEvent] = useState(null);
  const [loading, setLoading] = useState(true);
  const [open, setOpen] = useState(false);
  const [qty, setQty] = useState({});
  const [coupon, setCoupon] = useState("");
  const [useCredits, setUseCredits] = useState(false);
  const [quote, setQuote] = useState(null);
  const [paying, setPaying] = useState(false);

  useEffect(() => {
    setLoading(true);
    api.get(`/events/${id}`).then((r) => setEvent(r.data)).catch(() => setEvent(null)).finally(() => setLoading(false));
  }, [id]);

  const items = Object.entries(qty).filter(([, q]) => q > 0).map(([category_id, q]) => ({ category_id, qty: q }));

  const fetchQuote = useCallback(async () => {
    if (!items.length) { setQuote(null); return; }
    try {
      const { data } = await api.post("/bookings/quote", { event_id: id, items, coupon_code: coupon || null, use_credits: useCredits });
      setQuote(data);
    } catch (e) {
      if (coupon) toast.error(apiErr(e));
      setQuote(null);
    }
  }, [JSON.stringify(items), coupon, useCredits, id]);

  useEffect(() => { if (open) fetchQuote(); }, [open, fetchQuote]);

  const openBooking = () => {
    if (!user) { toast.info("Please log in to book."); navigate("/login"); return; }
    if (user.role !== "customer") { toast.error("Switch to a customer account to book tickets."); return; }
    setOpen(true);
  };

  const step = (catId, delta) => setQty((s) => ({ ...s, [catId]: Math.max(0, (s[catId] || 0) + delta) }));

  const pay = async () => {
    setPaying(true);
    try {
      const { data } = await api.post("/bookings", { event_id: id, items, coupon_code: coupon || null, use_credits: useCredits });
      toast.success("Booking confirmed! 🎟️");
      setOpen(false);
      navigate(`/bookings/${data.id}`);
    } catch (e) { toast.error(apiErr(e)); } finally { setPaying(false); }
  };

  if (loading) return <PageLoader label="Loading event" />;
  if (!event) return <div className="mx-auto max-w-3xl px-4 py-20 text-center text-muted-foreground">Event not found.</div>;

  const show = (event.shows || [])[0] || {};
  const soldOut = event.capacity && event.sold >= event.capacity;

  return (
    <div>
      {/* hero */}
      <div className="relative">
        <div className="h-[38vh] md:h-[46vh] max-h-[80vh] relative overflow-hidden">
          <img src={event.banner} alt={event.title} className="w-full h-full object-cover" />
          <div className="absolute inset-0 bg-gradient-to-t from-background via-background/40 to-black/20" />
        </div>
        <div className="mx-auto max-w-7xl px-4 md:px-6">
          <button onClick={() => navigate(-1)} className="absolute top-4 left-4 md:left-8 z-10 inline-flex items-center gap-1 px-3 h-9 rounded-full glass text-sm font-medium"><ArrowLeft size={16} /> Back</button>
          <div className="-mt-24 md:-mt-28 relative z-10 grid lg:grid-cols-12 gap-8">
            <div className="lg:col-span-8">
              <div className="rounded-xl overflow-hidden w-40 md:w-48 shadow-xl border border-border">
                <SmartImage src={event.banner} alt={event.title} ratio="poster" rounded="rounded-none" />
              </div>
              <span className="inline-block mt-4 px-2.5 py-1 rounded-full bg-primary/10 text-primary text-xs font-semibold capitalize">{event.genre}</span>
              <h1 className="font-heading text-3xl md:text-5xl font-bold tracking-tighter mt-3 leading-tight">{event.title}</h1>
              <div className="mt-4 flex flex-wrap gap-x-6 gap-y-2 text-sm text-muted-foreground">
                <span className="inline-flex items-center gap-1.5"><CalendarBlank size={16} className="text-primary" /> {fmtDate(show.date)}</span>
                <span className="inline-flex items-center gap-1.5"><Clock size={16} className="text-primary" /> {show.time || "TBA"}</span>
                <span className="inline-flex items-center gap-1.5"><MapPin size={16} className="text-primary" /> {event.venue}, {event.city}</span>
              </div>
              {event.organizer_name && <p className="mt-2 text-sm text-muted-foreground">By <span className="font-semibold text-foreground">{event.organizer_name}</span></p>}

              <div className="mt-8 space-y-8">
                <div>
                  <h3 className="font-heading text-xl font-semibold mb-2">About</h3>
                  <p className="text-foreground/80 leading-relaxed">{event.description}</p>
                </div>
                {event.highlights?.length > 0 && (
                  <div>
                    <h3 className="font-heading text-xl font-semibold mb-3">Highlights</h3>
                    <div className="flex flex-wrap gap-2">
                      {event.highlights.map((h, i) => <span key={i} className="px-3 py-1.5 rounded-full bg-muted text-sm">{h}</span>)}
                    </div>
                  </div>
                )}
                {event.faqs?.length > 0 && (
                  <div>
                    <h3 className="font-heading text-xl font-semibold mb-2">FAQs</h3>
                    <Accordion type="single" collapsible className="w-full">
                      {event.faqs.map((f, i) => (
                        <AccordionItem key={i} value={`f${i}`}>
                          <AccordionTrigger className="text-left">{f.q}</AccordionTrigger>
                          <AccordionContent className="text-muted-foreground">{f.a}</AccordionContent>
                        </AccordionItem>
                      ))}
                    </Accordion>
                  </div>
                )}
                {(event.terms || event.refund_policy) && (
                  <div className="text-sm text-muted-foreground space-y-2 border-t border-border pt-6">
                    {event.age_restriction && <p><span className="font-semibold text-foreground">Age:</span> {event.age_restriction}</p>}
                    {event.terms && <p><span className="font-semibold text-foreground">Terms:</span> {event.terms}</p>}
                    {event.refund_policy && <p><span className="font-semibold text-foreground">Refunds:</span> {event.refund_policy}</p>}
                  </div>
                )}
              </div>
            </div>

            {/* sticky booking card */}
            <div className="lg:col-span-4">
              <div className="lg:sticky lg:top-20 rounded-xl border border-border bg-card p-6">
                <div className="text-sm text-muted-foreground">Starting from</div>
                <div className="font-heading text-3xl font-bold tracking-tight">{event.is_free ? "Free" : money(event.min_price)}</div>
                <div className="mt-4 space-y-2">
                  {event.ticket_categories?.map((c) => {
                    const left = c.quantity - c.sold;
                    return (
                      <div key={c.id} className="flex items-center justify-between text-sm py-1.5 border-b border-border/60 last:border-0">
                        <div><div className="font-medium">{c.name}</div><div className="text-xs text-muted-foreground">{left > 0 ? `${left} left` : "Sold out"}</div></div>
                        <div className="font-semibold">{event.is_free ? "Free" : money(c.price)}</div>
                      </div>
                    );
                  })}
                </div>
                <Button onClick={openBooking} disabled={soldOut} data-testid="book-now-btn" className="w-full h-12 mt-5 rounded-full text-base">
                  {soldOut ? "Sold Out" : <><Ticket weight="fill" className="mr-2" /> Book Tickets</>}
                </Button>
                <p className="mt-3 text-xs text-muted-foreground inline-flex items-center gap-1.5"><ShieldCheck size={14} className="text-emerald-600" /> Secure checkout · Instant QR ticket</p>
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* booking dialog */}
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="max-w-lg max-h-[90vh] overflow-y-auto" data-testid="booking-dialog">
          <DialogHeader><DialogTitle className="font-heading text-2xl">Book · {event.title}</DialogTitle></DialogHeader>
          <div className="space-y-3">
            {event.ticket_categories?.map((c) => {
              const left = c.quantity - c.sold;
              return (
                <div key={c.id} className="flex items-center justify-between p-3 rounded-lg border border-border">
                  <div>
                    <div className="font-medium">{c.name} <span className="text-xs text-muted-foreground">({c.type})</span></div>
                    <div className="text-sm text-muted-foreground">{event.is_free ? "Free" : money(c.price)} · {left > 0 ? `${left} left` : "Sold out"}</div>
                  </div>
                  <div className="flex items-center gap-2">
                    <button onClick={() => step(c.id, -1)} disabled={!qty[c.id]} data-testid={`dec-${c.id}`} className="w-8 h-8 grid place-items-center rounded-full border border-border disabled:opacity-40 btn-press"><Minus size={14} /></button>
                    <span className="w-6 text-center font-semibold" data-testid={`qty-${c.id}`}>{qty[c.id] || 0}</span>
                    <button onClick={() => step(c.id, 1)} disabled={left <= (qty[c.id] || 0)} data-testid={`inc-${c.id}`} className="w-8 h-8 grid place-items-center rounded-full bg-foreground text-background disabled:opacity-40 btn-press"><Plus size={14} /></button>
                  </div>
                </div>
              );
            })}

            {!event.is_free && (
              <>
                <div className="flex gap-2">
                  <div className="relative flex-1">
                    <Tag size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground" />
                    <Input data-testid="coupon-input" value={coupon} onChange={(e) => setCoupon(e.target.value.toUpperCase())} placeholder="Coupon code (try WELCOME10)" className="pl-9 h-10" />
                  </div>
                  <Button variant="outline" onClick={fetchQuote} data-testid="apply-coupon">Apply</Button>
                </div>
                <label className="flex items-center justify-between p-3 rounded-lg border border-border cursor-pointer">
                  <span className="inline-flex items-center gap-2 text-sm"><Gift size={18} className="text-primary" /> Use my Event Credits</span>
                  <Switch checked={useCredits} onCheckedChange={setUseCredits} data-testid="use-credits" />
                </label>
              </>
            )}

            {quote && (
              <div className="rounded-lg bg-muted p-4 text-sm space-y-1.5" data-testid="price-breakup">
                <Row l="Subtotal" v={money(quote.subtotal)} />
                {quote.discount > 0 && <Row l="Coupon discount" v={`− ${money(quote.discount)}`} accent />}
                {quote.convenience_fee > 0 && <Row l="Convenience fee" v={money(quote.convenience_fee)} />}
                {quote.gst > 0 && <Row l="GST" v={money(quote.gst)} />}
                {quote.credits_amount > 0 && <Row l={`Event credits (${quote.credits_points} pts)`} v={`− ${money(quote.credits_amount)}`} accent />}
                <div className="h-px bg-border my-2" />
                <div className="flex justify-between font-heading text-lg font-semibold"><span>Total</span><span data-testid="total-amount">{money(quote.total)}</span></div>
                {quote.earn_points > 0 && <div className="text-xs text-emerald-700 pt-1">You'll earn {quote.earn_points} credits on this booking.</div>}
              </div>
            )}
          </div>
          <DialogFooter>
            <Button onClick={pay} disabled={!items.length || paying} data-testid="pay-btn" className="w-full h-12 rounded-full text-base">
              {paying ? "Processing payment…" : quote ? `Pay ${money(quote.total)}` : "Select tickets"}
            </Button>
          </DialogFooter>
          <p className="text-xs text-center text-muted-foreground -mt-2">Simulated payment for demo. Razorpay-ready.</p>
        </DialogContent>
      </Dialog>
    </div>
  );
}

function Row({ l, v, accent }) {
  return <div className="flex justify-between"><span className="text-muted-foreground">{l}</span><span className={accent ? "text-emerald-700 font-medium" : ""}>{v}</span></div>;
}
