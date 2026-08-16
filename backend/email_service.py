import os
import re
import ipaddress
import logging
import httpx
from html import escape
from html.parser import HTMLParser
from urllib.parse import urlparse

logger = logging.getLogger("eventra.email")

EMAIL_BASE_URL = "https://integrations.emergentagent.com"
EMAIL_KEY = os.environ.get("EMERGENT_EMAIL_KEY", "")
EMAIL_FROM_NAME = os.environ.get("EMAIL_FROM_NAME", "Eventra")
EMAIL_REPLY_TO = os.environ.get("EMAIL_REPLY_TO")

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


async def send_email(*, to: str, subject: str, html: str) -> str | None:
    _assert_safe_email(subject, html)
    payload = {"to": [to], "subject": subject, "html": html, "from_name": EMAIL_FROM_NAME}
    if EMAIL_REPLY_TO:
        payload["contact_email"] = EMAIL_REPLY_TO
    try:
        async with httpx.AsyncClient(timeout=30) as c:
            resp = await c.post(f"{EMAIL_BASE_URL}/api/v1/email/send",
                                headers={"X-Email-Key": EMAIL_KEY}, json=payload)
        resp.raise_for_status()
        return resp.json().get("id")
    except Exception as e:
        logger.error(f"Email send error to {to}: {e}")
        return None


def _wrap(inner: str) -> str:
    return (f'<table role="presentation" width="100%" style="background:#FAFAFA;padding:0;margin:0">'
            f'<tr><td align="center" style="padding:32px 12px">'
            f'<table role="presentation" width="560" style="background:#FFFFFF;border:1px solid #E5E5E5;border-radius:8px;overflow:hidden">'
            f'<tr><td style="background:#0A0A0B;padding:20px 28px">'
            f'<span style="color:#E63946;font-family:Arial,sans-serif;font-size:22px;font-weight:800;letter-spacing:-0.5px">{escape(EMAIL_FROM_NAME)}</span></td></tr>'
            f'<tr><td style="padding:28px;font-family:Arial,sans-serif;color:#0A0A0B;font-size:15px;line-height:1.6">{inner}'
            f'<p style="font-size:12px;color:#888;margin-top:28px">Sent by {escape(EMAIL_FROM_NAME)}. We never ask for your password, OTP or card details by email.</p>'
            f'</td></tr></table></td></tr></table>')


async def send_otp_email(to: str, name: str, otp: str, purpose: str = "verify your email"):
    inner = (f'<p>Hi {escape(name or "there")},</p>'
             f'<p>Use the following One-Time Password to {escape(purpose)}. It expires in 10 minutes.</p>'
             f'<p style="font-size:34px;font-weight:800;letter-spacing:8px;color:#E63946;margin:24px 0">{escape(otp)}</p>'
             f'<p>If you did not request this, you can safely ignore this email.</p>')
    return await send_email(to=to, subject=f"{EMAIL_FROM_NAME} verification code: {otp}", html=_wrap(inner))


async def send_generic_email(to: str, name: str, heading: str, lines: list):
    body = f'<p>Hi {escape(name or "there")},</p><h2 style="font-size:20px;margin:8px 0 12px">{escape(heading)}</h2>'
    for ln in lines:
        body += f'<p>{escape(ln)}</p>'
    return await send_email(to=to, subject=f"{EMAIL_FROM_NAME}: {heading}", html=_wrap(body))
