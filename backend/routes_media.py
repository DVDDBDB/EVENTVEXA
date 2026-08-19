"""Event media upload/serve (images + videos) with AI image moderation + AI polish."""
import asyncio
import io
import uuid
import logging

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from fastapi.responses import Response
from pydantic import BaseModel
from PIL import Image

from core import db, gen_id, now_iso, require_roles
import media_storage
import ai_service

router = APIRouter()
logger = logging.getLogger("eventra.media")

IMAGE_EXT = {"jpg", "jpeg", "png", "gif", "webp"}
VIDEO_EXT = {"mp4", "webm", "mov", "m4v"}
MAX_IMAGE = 12 * 1024 * 1024
MAX_VIDEO = 200 * 1024 * 1024


@router.post("/media/upload")
async def upload_media(file: UploadFile = File(...), user=Depends(require_roles("organizer"))):
    ct, ext = media_storage.guess_ct(file.filename or "")
    if ext not in IMAGE_EXT and ext not in VIDEO_EXT:
        raise HTTPException(400, "Unsupported file type. Use JPG/PNG/WEBP/GIF images or MP4/WEBM/MOV videos.")
    kind = "image" if ext in IMAGE_EXT else "video"
    data = await file.read()
    limit = MAX_IMAGE if kind == "image" else MAX_VIDEO
    if len(data) > limit:
        raise HTTPException(413, f"{kind.title()} too large (max {limit // (1024 * 1024)}MB).")

    moderation = {"status": "approved", "reason": None}
    if kind == "image":
        moderation = await ai_service.moderate_image(data, ct, f"imgmod_{user['id']}")
        if moderation.get("status") == "rejected":
            raise HTTPException(400, "This image was blocked by AI moderation — " +
                                (moderation.get("reason") or "it may contain inappropriate content."))

    path = f"{media_storage.APP_NAME}/events/{user['id']}/{uuid.uuid4().hex}.{ext}"
    try:
        result = await asyncio.to_thread(media_storage.put_object, path, data, ct)
    except Exception as e:
        logger.error(f"media upload failed: {e}")
        raise HTTPException(502, "Upload failed. Please try again in a moment.")

    mid = gen_id("med_")
    doc = {"id": mid, "user_id": user["id"], "storage_path": result["path"], "kind": kind,
           "content_type": ct, "size": result.get("size", len(data)), "original_filename": file.filename,
           "moderation": moderation, "is_deleted": False, "created_at": now_iso()}
    await db.media.insert_one(dict(doc))
    return {"id": mid, "kind": kind, "url": f"/api/media/file/{mid}", "content_type": ct,
            "moderation": moderation, "size": doc["size"]}


@router.get("/media/file/{mid}")
async def serve_media(mid: str):
    rec = await db.media.find_one({"id": mid, "is_deleted": False}, {"_id": 0})
    if not rec:
        raise HTTPException(404, "Media not found")
    try:
        data, ct = await asyncio.to_thread(media_storage.get_object, rec["storage_path"])
    except Exception:
        raise HTTPException(404, "Media not available")
    return Response(content=data, media_type=rec.get("content_type", ct),
                    headers={"Cache-Control": "public, max-age=86400"})


# ---------------- AI polish: smart crop + smart ordering ----------------
ASPECTS = {"16:9": (16, 9), "1:1": (1, 1), "4:3": (4, 3), "3:2": (3, 2)}


def _focal_crop(data: bytes, box, aspect: str) -> bytes:
    aw, ah = ASPECTS.get(aspect, (16, 9))
    img = Image.open(io.BytesIO(data))
    if img.mode not in ("RGB",):
        img = img.convert("RGB")
    W, H = img.size
    target = aw / ah
    cx, cy = (W / 2, H / 2)
    if box:
        cx = (box["x"] + box["w"] / 2) * W
        cy = (box["y"] + box["h"] / 2) * H
    if W / H > target:
        ch = H
        cw = int(round(H * target))
    else:
        cw = W
        ch = int(round(W / target))
    left = max(0, min(int(round(cx - cw / 2)), W - cw))
    top = max(0, min(int(round(cy - ch / 2)), H - ch))
    cropped = img.crop((left, top, left + cw, top + ch))
    max_w = 1600
    if cropped.width > max_w:
        cropped = cropped.resize((max_w, int(round(cropped.height * max_w / cropped.width))))
    out = io.BytesIO()
    cropped.save(out, format="JPEG", quality=88)
    return out.getvalue()


def _thumb_b64(data: bytes) -> str:
    import base64
    img = Image.open(io.BytesIO(data))
    if img.mode not in ("RGB",):
        img = img.convert("RGB")
    img.thumbnail((320, 320))
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=70)
    return base64.b64encode(out.getvalue()).decode()


class CropBody(BaseModel):
    aspect: str = "16:9"


@router.post("/media/{mid}/smart-crop")
async def smart_crop(mid: str, body: CropBody, user=Depends(require_roles("organizer"))):
    rec = await db.media.find_one({"id": mid, "user_id": user["id"], "is_deleted": False}, {"_id": 0})
    if not rec:
        raise HTTPException(404, "Media not found")
    if rec.get("kind") != "image":
        raise HTTPException(400, "Only images can be AI-cropped.")
    try:
        data, ct = await asyncio.to_thread(media_storage.get_object, rec["storage_path"])
    except Exception:
        raise HTTPException(404, "Original image not available")
    box = await ai_service.smart_crop_box(data, ct, body.aspect, f"crop_{user['id']}")
    try:
        cropped = await asyncio.to_thread(_focal_crop, data, box, body.aspect)
    except Exception as e:
        logger.error(f"crop failed: {e}")
        raise HTTPException(500, "Could not crop this image.")
    path = f"{media_storage.APP_NAME}/events/{user['id']}/{uuid.uuid4().hex}.jpg"
    try:
        result = await asyncio.to_thread(media_storage.put_object, path, cropped, "image/jpeg")
    except Exception as e:
        logger.error(f"cropped upload failed: {e}")
        raise HTTPException(502, "Upload failed. Please try again in a moment.")
    nid = gen_id("med_")
    doc = {"id": nid, "user_id": user["id"], "storage_path": result["path"], "kind": "image",
           "content_type": "image/jpeg", "size": result.get("size", len(cropped)),
           "original_filename": (rec.get("original_filename") or "cover") + "-cropped.jpg",
           "moderation": {"status": "approved", "reason": None}, "derived_from": mid,
           "is_deleted": False, "created_at": now_iso()}
    await db.media.insert_one(dict(doc))
    return {"id": nid, "kind": "image", "url": f"/api/media/file/{nid}", "ai": bool(box), "aspect": body.aspect}


class OrderBody(BaseModel):
    items: list


@router.post("/media/smart-order")
async def smart_order(body: OrderBody, user=Depends(require_roles("organizer"))):
    items = body.items or []
    images = [it for it in items if it.get("kind") == "image" and it.get("id")]
    videos = [it for it in items if it.get("kind") != "image"]
    if len(images) < 2:
        return {"items": items, "changed": False}
    thumbs = []
    for it in images[:8]:
        rec = await db.media.find_one({"id": it["id"], "user_id": user["id"], "is_deleted": False}, {"_id": 0})
        if not rec:
            continue
        try:
            data, _ = await asyncio.to_thread(media_storage.get_object, rec["storage_path"])
            b64 = await asyncio.to_thread(_thumb_b64, data)
            thumbs.append({"id": it["id"], "b64": b64})
        except Exception:
            continue
    order = await ai_service.rank_event_images(thumbs, f"order_{user['id']}") if len(thumbs) >= 2 else None
    if not order:
        return {"items": items, "changed": False}
    by_id = {it["id"]: it for it in images}
    ranked = [by_id[i] for i in order if i in by_id]
    ranked_ids = set(order)
    ranked += [it for it in images if it["id"] not in ranked_ids]
    return {"items": ranked + videos, "changed": True}
