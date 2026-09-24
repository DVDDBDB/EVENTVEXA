import os
import re
import ipaddress
import logging
import httpx
from html import escape
from html.parser import HTMLParser
from urllib.parse import urlparse

from core import db, gen_id, now_iso

logger = logging.getLogger("eventra.email")

RESEND_API_URL = "https://api.resend.com/emails"
RESEND_API_KEY = os.environ.get("RESEND_API_KEY", "")
RESEND_FROM_EMAIL = os.environ.get("RESEND_FROM_EMAIL", "")
RESEND_REPLY_TO = os.environ.get("RESEND_REPLY_TO")
EMAIL_FROM_NAME = os.environ.get("EMAIL_FROM_NAME", "EventVexa")
EMAIL_LOGO_URL = os.environ.get("EMAIL_LOGO_URL", "")
SUPPORT_EMAIL = os.environ.get("SUPPORT_EMAIL") or RESEND_REPLY_TO or ""
APP_BASE_URL = os.environ.get("APP_BASE_URL", "").rstrip("/")

_SHORTENERS = ("bit.ly", "tinyurl.com", "t.co", "is.gd", "cutt.ly", "goo.gl", "rebrand.ly")
_CRED_ASK = ("reply with your password", "reply with the code", "send your password", "cvv",
             "send us your password", "enter your password below", "confirm your card number",
             "your full card number", "seed phrase", "recovery phrase", "verify your card",
             "social security number", "confirm your bank details")
_HOSTISH = re.compile(r"\b(?:https?://)?((?:[a-z0-9-]+\.)+[a-z]{2,})", re.I)


def _host_ok(host: str) -> bool:
    if not host or "xn--" in host:
        return False
    try:
        ipaddress.ip_address(host)
        return False
    except ValueError:
        pass
    return not any(host == s or host.endswith("." + s) for s in _SHORTENERS)


def _same_site(shown: str, real: str) -> bool:
    return shown == real or real.endswith("." + shown) or shown.endswith("." + real)


class _EmailScan(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags, self.urls, self.anchors = set(), [], []
        self._href, self._text = None, []

    def handle_starttag(self, tag, attrs):
        self.tags.add(tag.lower())
        self.urls += [v for k, v in attrs if k.lower() in ("href", "src") and v]
        if tag.lower() == "a":
            self._href = dict((k.lower(), v) for k, v in attrs).get("href")
            self._text = []

    def handle_data(self, data):
        if self._href is not None:
            self._text.append(data)

    def handle_endtag(self, tag):
        if tag.lower() == "a" and self._href is not None:
            self.anchors.append((self._href, "".join(self._text)))
            self._href, self._text = None, []


def _assert_safe_email(subject: str, html: str) -> None:
    scan = _EmailScan()
    scan.feed(html)
    if scan.tags & {"form", "input", "textarea", "select"}:
        raise ValueError("No forms or input fields in email (G2)")
    body = f"{subject}\n{html}".lower()
    for p in _CRED_ASK:
        if p in body:
            raise ValueError(f"Email asks the recipient for credentials: {p!r} (G2)")
    for url in scan.urls:
        low = url.strip().lower()
        if low.startswith(("mailto:", "tel:", "cid:", "#")):
            continue
        if not low.startswith("https://"):
            raise ValueError(f"Email links/assets must be absolute https: {url!r} (G3)")
        host = urlparse(low).hostname or ""
        if not _host_ok(host) or urlparse(low).username is not None:
            raise ValueError(f"Shortened, numeric-host or credential-bearing URL: {url!r} (G3)")
    for href, text in scan.anchors:
        real = urlparse(href.strip().lower()).hostname or ""
        if not real:
            continue
        for m in _HOSTISH.finditer(text):
            if not _same_site(m.group(1).lower(), real):
                raise ValueError(f"Anchor text {m.group(1)!r} != real link host {real!r} (G3)")


async def _log_email(to, subject, kind, status, resend_id=None, http_status=None, error=None):
    try:
        await db.email_logs.insert_one({
            "id": gen_id("eml_"), "to": to, "subject": subject, "kind": kind,
            "status": status, "resend_id": resend_id, "http_status": http_status,
            "error": error, "events": [], "created_at": now_iso(), "updated_at": now_iso(),
        })
    except Exception as e:
        logger.warning(f"email_log insert failed: {e}")


async def record_email_event(email_id: str, event_type: str):
    """Update an email log from a Resend webhook (delivered / bounced / complained / opened...)."""
    if not email_id:
        return False
    status_map = {
        "email.delivered": "delivered", "email.bounced": "bounced",
        "email.complained": "complained", "email.delivery_delayed": "delayed",
    }
    upd = {"updated_at": now_iso()}
    if event_type in status_map:
        upd["status"] = status_map[event_type]
    res = await db.email_logs.update_one(
        {"resend_id": email_id},
        {"$set": upd, "$push": {"events": {"type": event_type, "at": now_iso()}}},
    )
    return res.matched_count > 0


async def send_email(*, to: str, subject: str, html: str, attachments: list | None = None,
                     kind: str = "generic") -> str | None:
    try:
        _assert_safe_email(subject, html)
    except ValueError as e:
        await _log_email(to, subject, kind, "blocked", error=str(e))
        raise
    if not RESEND_API_KEY or not RESEND_FROM_EMAIL:
        logger.error("Email not sent: RESEND_API_KEY / RESEND_FROM_EMAIL not configured")
        await _log_email(to, subject, kind, "failed", error="RESEND_API_KEY/RESEND_FROM_EMAIL not configured")
        return None
    sender = f"{EMAIL_FROM_NAME} <{RESEND_FROM_EMAIL}>" if EMAIL_FROM_NAME else RESEND_FROM_EMAIL
    payload = {"from": sender, "to": [to], "subject": subject, "html": html}
    if RESEND_REPLY_TO:
        payload["reply_to"] = RESEND_REPLY_TO
    if attachments:
        payload["attachments"] = [{"filename": a["filename"], "content": a["content"]} for a in attachments]
    try:
        async with httpx.AsyncClient(timeout=30) as c:
            resp = await c.post(RESEND_API_URL,
                                headers={"Authorization": f"Bearer {RESEND_API_KEY}",
                                         "Content-Type": "application/json"}, json=payload)
        if 200 <= resp.status_code < 300:
            rid = resp.json().get("id")
            await _log_email(to, subject, kind, "sent", resend_id=rid, http_status=resp.status_code)
            return rid
        logger.error(f"Resend send failed to {to}: HTTP {resp.status_code}")
        await _log_email(to, subject, kind, "failed", http_status=resp.status_code,
                         error=(resp.text or "")[:300])
        return None
    except Exception as e:
        logger.error(f"Resend email send error to {to}: {e}")
        await _log_email(to, subject, kind, "failed", error=str(e)[:300])
        return None


def _wrap(inner: str) -> str:
    logo = (f'<img src="{escape(EMAIL_LOGO_URL)}" alt="{escape(EMAIL_FROM_NAME)}" '
            f'height="40" style="height:40px;display:block;border:0;outline:none"/>'
            if EMAIL_LOGO_URL else
            f'<span style="color:#7C3AED;font-family:Arial,sans-serif;font-size:22px;'
            f'font-weight:800;letter-spacing:-0.5px">{escape(EMAIL_FROM_NAME)}</span>')
    contact = (f'<a href="mailto:{escape(SUPPORT_EMAIL)}" style="color:#7C3AED;text-decoration:none">{escape(SUPPORT_EMAIL)}</a>'
               if SUPPORT_EMAIL else "")
    footer_links = []
    if APP_BASE_URL:
        footer_links.append(f'<a href="{escape(APP_BASE_URL)}" style="color:#888;text-decoration:underline">Visit {escape(EMAIL_FROM_NAME)}</a>')
    if contact:
        footer_links.append(f'Need help? {contact}')
    if SUPPORT_EMAIL:
        footer_links.append(f'<a href="mailto:{escape(SUPPORT_EMAIL)}?subject=Unsubscribe" style="color:#888;text-decoration:underline">Unsubscribe</a>')
    footer_line = ' &nbsp;·&nbsp; '.join(footer_links)
    return (f'<table role="presentation" width="100%" style="background:#F4F4F5;padding:0;margin:0">'
            f'<tr><td align="center" style="padding:32px 12px">'
            f'<table role="presentation" width="560" style="background:#FFFFFF;border:1px solid #E5E5E5;border-radius:12px;overflow:hidden">'
            f'<tr><td style="background:#16142E;padding:20px 28px">{logo}</td></tr>'
            f'<tr><td style="height:4px;background:#7C3AED;line-height:4px;font-size:0">&nbsp;</td></tr>'
            f'<tr><td style="padding:28px;font-family:Arial,sans-serif;color:#16142E;font-size:15px;line-height:1.6">{inner}</td></tr>'
            f'<tr><td style="background:#16142E;padding:20px 28px;font-family:Arial,sans-serif">'
            f'<p style="color:#BBB;font-size:12px;margin:0 0 6px;line-height:1.6">{footer_line}</p>'
            f'<p style="color:#666;font-size:11px;margin:0;line-height:1.6">© {escape(EMAIL_FROM_NAME)}. We never ask for your password, OTP or card details by email.</p>'
            f'</td></tr>'
            f'</table></td></tr></table>')


async def send_otp_email(to: str, name: str, otp: str, purpose: str = "verify your email"):
    inner = (f'<p>Hi {escape(name or "there")},</p>'
             f'<p>Use the following One-Time Password to {escape(purpose)}. It expires in 10 minutes.</p>'
             f'<p style="font-size:34px;font-weight:800;letter-spacing:8px;color:#7C3AED;margin:24px 0">{escape(otp)}</p>'
             f'<p>If you did not request this, you can safely ignore this email.</p>')
    return await send_email(to=to, subject=f"{EMAIL_FROM_NAME} verification code: {otp}",
                            html=_wrap(inner), kind="otp")


async def send_generic_email(to: str, name: str, heading: str, lines: list, kind: str = "notification"):
    body = f'<p>Hi {escape(name or "there")},</p><h2 style="font-size:20px;margin:8px 0 12px">{escape(heading)}</h2>'
    for ln in lines:
        body += f'<p>{escape(ln)}</p>'
    return await send_email(to=to, subject=f"{EMAIL_FROM_NAME}: {heading}", html=_wrap(body), kind=kind)


def _btn(href: str, label: str) -> str:
    return (f'<a href="{escape(href)}" style="display:inline-block;background:#7C3AED;color:#fff;'
            f'text-decoration:none;font-weight:700;padding:12px 22px;border-radius:999px;'
            f'font-family:Arial,sans-serif;font-size:14px">{escape(label)}</a>')


async def send_ticket_email(*, to: str, name: str, booking: dict, tickets: list, app_url: str, pdf_bytes: bytes):
    import base64
    ev = escape(booking.get("event_title", "your event"))
    occ = escape(booking.get("occurrence_label", ""))
    count = booking.get("ticket_count", len(tickets))
    paid = booking.get("paid")
    paid_line = f". Total paid: ₹{booking.get('total', 0)}." if paid else "."
    occ_part = f" ({occ})" if occ else ""
    rows = (f'<tr><td style="padding:6px 0;color:#555">When</td><td style="text-align:right;font-weight:600">{escape(booking.get("show_date",""))} · {escape(booking.get("show_time","") or "TBA")}</td></tr>'
            f'<tr><td style="padding:6px 0;color:#555">Where</td><td style="text-align:right;font-weight:600">{escape(booking.get("venue",""))}, {escape(booking.get("city",""))}</td></tr>'
            f'<tr><td style="padding:6px 0;color:#555">Tickets</td><td style="text-align:right;font-weight:600">{count}</td></tr>')
    receipt_html = ""
    if paid:
        inv = booking.get("invoice_number") or booking.get("invoice_id") or ""
        li_rows = "".join(
            f'<tr><td style="padding:3px 0;color:#555">{escape(str(it.get("name", "Ticket")))} × {it.get("qty", 1)}</td><td></td></tr>'
            for it in (booking.get("line_items") or []))
        totals = f'<tr><td style="padding:3px 0;color:#555">Subtotal</td><td style="text-align:right">₹{booking.get("subtotal", 0)}</td></tr>'
        if booking.get("discount"):
            totals += f'<tr><td style="padding:3px 0;color:#555">Discount</td><td style="text-align:right">-₹{booking.get("discount")}</td></tr>'
        if booking.get("convenience_fee"):
            totals += f'<tr><td style="padding:3px 0;color:#555">Convenience fee</td><td style="text-align:right">₹{booking.get("convenience_fee")}</td></tr>'
        if booking.get("gst"):
            totals += f'<tr><td style="padding:3px 0;color:#555">GST</td><td style="text-align:right">₹{booking.get("gst")}</td></tr>'
        heading = "Payment receipt" + (f" · {escape(str(inv))}" if inv else "")
        receipt_html = (f'<h3 style="font-size:15px;margin:18px 0 6px">{heading}</h3>'
                        f'<table role="presentation" width="100%" style="border:1px solid #eee;border-radius:8px;padding:10px 14px;margin:0 0 18px;font-family:Arial,sans-serif;font-size:13px">'
                        f'{li_rows}{totals}'
                        f'<tr><td style="padding:8px 0 0;font-weight:700;border-top:1px solid #eee">Total paid</td>'
                        f'<td style="text-align:right;font-weight:700;border-top:1px solid #eee">₹{booking.get("total", 0)}</td></tr>'
                        f'</table>')
    inner = (f'<p>Hi {escape(name or "there")},</p>'
             f'<h2 style="font-size:20px;margin:8px 0 6px">Your tickets are confirmed 🎟️</h2>'
             f'<p style="margin:0 0 14px">Booking for <strong>{ev}</strong>{occ_part} is confirmed{paid_line}</p>'
             f'<table role="presentation" width="100%" style="border:1px solid #eee;border-radius:8px;padding:10px 14px;margin:0 0 18px;font-family:Arial,sans-serif;font-size:14px">{rows}</table>'
             f'{receipt_html}'
             f'<p style="margin:0 0 16px">Your branded e-ticket (with QR) is attached as a PDF. '
             f'Show the QR at the entry gate.</p>')
    if app_url:
        first = tickets[0] if tickets else None
        link = f"{app_url}/t/{first['share_token']}" if first else f"{app_url}/bookings/{booking.get('id','')}"
        inner += f'<p style="margin:8px 0 4px">{_btn(link, "View / download your ticket")}</p>'
    map_link = ((tickets[0] or {}).get("map_link") if tickets else None) or booking.get("map_link")
    if map_link:
        inner += f'<p style="margin:8px 0 4px">{_btn(map_link, "Get directions (Google Maps)")}</p>'
    return await send_email(
        to=to, subject=f"{EMAIL_FROM_NAME}: Your tickets for {booking.get('event_title','your event')}",
        html=_wrap(inner), kind="ticket",
        attachments=[{"filename": f"EventVexa-Ticket-{(booking.get('id') or 'ticket')[:12]}.pdf",
                      "content": base64.b64encode(pdf_bytes).decode()}],
    )


async def send_reminder_email(*, to: str, name: str, event_title: str, when: str, heading: str, app_link: str, kind: str):
    verb = "Your event is tomorrow" if kind == "ticket" else "Your RSVP is for tomorrow"
    inner = (f'<p>Hi {escape(name or "there")},</p>'
             f'<h2 style="font-size:20px;margin:8px 0 6px">{escape(heading)}</h2>'
             f'<p style="margin:0 0 10px">This is a friendly reminder that <strong>{escape(event_title)}</strong> is happening tomorrow.</p>'
             f'<p style="margin:0 0 16px;color:#555">{escape(when)}</p>')
    if app_link:
        label = "View your ticket" if kind == "ticket" else "View your invitation"
        inner += f'<p style="margin:8px 0 4px">{_btn(app_link, label)}</p>'
    inner += '<p style="margin-top:14px;color:#555">See you there!</p>'
    return await send_email(to=to, subject=f"{EMAIL_FROM_NAME}: {event_title} is tomorrow",
                            html=_wrap(inner), kind="reminder")
