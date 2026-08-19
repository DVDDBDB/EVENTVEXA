"""Event media upload/serve (images + videos) with AI image moderation."""
import asyncio
import uuid
import logging

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from fastapi.responses import Response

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
