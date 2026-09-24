"""Branded EventVexa e-ticket PDF (one ticket per page)."""
import io
import base64
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from reportlab.lib.utils import ImageReader

RED = (0.902, 0.224, 0.275)      # #E63946
DARK = (0.039, 0.039, 0.043)     # #0A0A0B
GRAY = (0.45, 0.45, 0.47)
LIGHT = (0.90, 0.90, 0.90)
W, H = A4


def _qr_reader(data_url):
    try:
        b64 = data_url.split(",", 1)[1] if "," in data_url else data_url
        return ImageReader(io.BytesIO(base64.b64decode(b64)))
    except Exception:
        return None


def _trunc(c, text, font, size, max_w):
    text = text or ""
    if c.stringWidth(text, font, size) <= max_w:
        return text
    while text and c.stringWidth(text + "…", font, size) > max_w:
        text = text[:-1]
    return text + "…"


def _draw_ticket(c, booking, t, idx, total):
    # header band
    c.setFillColorRGB(*DARK)
    c.rect(0, H - 92, W, 92, fill=1, stroke=0)
    c.setFillColorRGB(*RED)
    c.setFont("Helvetica-Bold", 24)
    c.drawString(40, H - 58, "EVENTVEXA")
    c.setFillColorRGB(1, 1, 1)
    c.setFont("Helvetica-Bold", 12)
    c.drawRightString(W - 40, H - 50, "E-TICKET")
    c.setFillColorRGB(0.7, 0.7, 0.72)
    c.setFont("Helvetica", 9)
    c.drawRightString(W - 40, H - 66, f"Ticket {idx} of {total}")

    # event title + details
    y = H - 140
    c.setFillColorRGB(*DARK)
    c.setFont("Helvetica-Bold", 22)
    c.drawString(40, y, _trunc(c, t.get("event_title") or booking.get("event_title"), "Helvetica-Bold", 22, W - 80))
    y -= 30
    c.setFont("Helvetica", 12)
    c.setFillColorRGB(*GRAY)
    for line in [
        f"When:  {t.get('show_date','TBA')}  ·  {t.get('show_time','') or 'TBA'}",
        f"Where: {t.get('venue','')}, {t.get('city','')}",
        f"Guest: {t.get('holder_name') or booking.get('user_name') or '—'}",
        f"Booking: {booking.get('id','')}",
    ]:
        c.drawString(40, y, _trunc(c, line, "Helvetica", 12, W - 80))
        y -= 20

    # divider
    y -= 6
    c.setStrokeColorRGB(*LIGHT)
    c.setLineWidth(1)
    c.line(40, y, W - 40, y)

    # category
    y -= 34
    c.setFillColorRGB(*RED)
    c.setFont("Helvetica-Bold", 15)
    c.drawCentredString(W / 2, y, (t.get("category") or "General").upper())

    # QR
    qr = _qr_reader(t.get("qr", ""))
    qr_size = 210
    qx = (W - qr_size) / 2
    qy = y - qr_size - 24
    if qr:
        c.setFillColorRGB(1, 1, 1)
        c.rect(qx - 10, qy - 10, qr_size + 20, qr_size + 20, fill=1, stroke=0)
        c.drawImage(qr, qx, qy, qr_size, qr_size, mask="auto")
    c.setFillColorRGB(*DARK)
    c.setFont("Helvetica-Bold", 16)
    c.drawCentredString(W / 2, qy - 34, t.get("code", ""))
    c.setFillColorRGB(*GRAY)
    c.setFont("Helvetica", 10)
    c.drawCentredString(W / 2, qy - 52, "Show this QR code at the entry gate")

    # directions (clickable Google Maps link, no API key)
    ml = t.get("map_link") or booking.get("map_link")
    if ml:
        c.setFillColorRGB(*RED)
        c.setFont("Helvetica-Bold", 10)
        c.drawCentredString(W / 2, qy - 70, "Get directions on Google Maps")
        c.linkURL(ml, (W / 2 - 130, qy - 76, W / 2 + 130, qy - 60), relative=0)

    # access checkpoints
    access = t.get("access_checkpoints") or []
    if access:
        ay = qy - 88
        c.setFillColorRGB(*DARK)
        c.setFont("Helvetica-Bold", 10)
        c.drawCentredString(W / 2, ay, "ACCESS: " + "  •  ".join(access[:6]))

    # footer
    c.setStrokeColorRGB(*LIGHT)
    c.line(40, 70, W - 40, 70)
    c.setFillColorRGB(*GRAY)
    c.setFont("Helvetica", 8.5)
    c.drawString(40, 54, "This ticket is valid for one entry and is subject to the event's terms & refund policy.")
    c.drawString(40, 42, "Duplicate or tampered QR codes will be rejected at the gate. Keep this ticket safe.")
    c.setFillColorRGB(*RED)
    c.setFont("Helvetica-Bold", 9)
    c.drawRightString(W - 40, 48, "eventra")


def build_ticket_pdf(booking: dict, tickets: list) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    if not tickets:
        tickets = [{"event_title": booking.get("event_title"), "show_date": booking.get("show_date"),
                    "show_time": booking.get("show_time"), "venue": booking.get("venue"),
                    "city": booking.get("city"), "category": "Entry", "code": booking.get("id", ""), "qr": ""}]
    for i, t in enumerate(tickets):
        _draw_ticket(c, booking, t, i + 1, len(tickets))
        c.showPage()
    c.save()
    buf.seek(0)
    return buf.getvalue()
