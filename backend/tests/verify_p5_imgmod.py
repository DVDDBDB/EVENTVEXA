"""One-off: verify Gemini vision image moderation actually runs on a realistic image."""
import io, os, requests
from dotenv import dotenv_values
from PIL import Image, ImageDraw

BASE = dotenv_values("/app/frontend/.env")["REACT_APP_BACKEND_URL"].rstrip("/")
API = BASE + "/api"
tok = requests.post(f"{API}/auth/login", json={"email": "organizer@eventra.example", "password": "Organizer@123"}, timeout=40).json()["token"]
H = {"Authorization": f"Bearer {tok}"}

img = Image.new("RGB", (800, 450), (25, 30, 70))
d = ImageDraw.Draw(img)
d.rectangle([50, 50, 750, 400], outline=(255, 200, 0), width=6)
d.text((100, 200), "EVENTRA LIVE CONCERT 2026", fill=(255, 255, 255))
buf = io.BytesIO(); img.save(buf, format="PNG")

r = requests.post(f"{API}/media/upload", headers=H, files={"file": ("TEST_p5_real.png", buf.getvalue(), "image/png")}, timeout=180)
print(r.status_code, r.text[:400])
if r.status_code == 200:
    mid = r.json()["id"]
    g = requests.get(BASE + r.json()["url"], timeout=60)
    print("serve", g.status_code, len(g.content), g.headers.get("content-type"))
    from pymongo import MongoClient
    e = dotenv_values("/app/backend/.env")
    MongoClient(e["MONGO_URL"])[e["DB_NAME"]].media.delete_one({"id": mid})
    print("cleaned up")
