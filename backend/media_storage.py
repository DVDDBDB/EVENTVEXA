"""Emergent-managed object storage for event images and videos."""
import os
import logging
import requests

logger = logging.getLogger("eventra.storage")

STORAGE_BASE = (os.environ.get("INTEGRATION_PROXY_URL") or "").strip() or "https://integrations.emergentagent.com"
STORAGE_URL = STORAGE_BASE.rstrip("/") + "/objstore/api/v1/storage"
EMERGENT_KEY = os.environ.get("EMERGENT_LLM_KEY")
APP_NAME = "eventra"

_storage_key = None

MIME = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "gif": "image/gif",
        "webp": "image/webp", "mp4": "video/mp4", "webm": "video/webm", "mov": "video/quicktime",
        "m4v": "video/x-m4v"}


def init_storage(force: bool = False):
    global _storage_key
    if _storage_key and not force:
        return _storage_key
    resp = requests.post(f"{STORAGE_URL}/init", json={"emergent_key": EMERGENT_KEY}, timeout=30)
    resp.raise_for_status()
    _storage_key = resp.json()["storage_key"]
    return _storage_key


def put_object(path: str, data: bytes, content_type: str) -> dict:
    def _do(k):
        return requests.put(f"{STORAGE_URL}/objects/{path}",
                            headers={"X-Storage-Key": k, "Content-Type": content_type},
                            data=data, timeout=180)
    r = _do(init_storage())
    if r.status_code == 404:
        r = _do(init_storage(force=True))
    r.raise_for_status()
    return r.json()


def get_object(path: str):
    def _do(k):
        return requests.get(f"{STORAGE_URL}/objects/{path}", headers={"X-Storage-Key": k}, timeout=120)
    r = _do(init_storage())
    if r.status_code == 404:
        r2 = _do(init_storage(force=True))
        if r2.status_code != 404:
            r = r2
    r.raise_for_status()
    return r.content, r.headers.get("Content-Type", "application/octet-stream")


def guess_ct(filename: str):
    ext = (filename.rsplit(".", 1)[-1] if "." in filename else "bin").lower()
    return MIME.get(ext, "application/octet-stream"), ext
