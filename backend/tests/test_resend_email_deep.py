"""Deep verification of the direct Resend transport (independent QA pass).
Verifies exact payload keys, auth header, reply_to gating, attachment shape,
safety-validation-before-send ordering, and no residual Emergent email refs.
Run: cd /app/backend && PYTHONPATH=/app/backend python3 tests/test_resend_email_deep.py
"""
import asyncio
import inspect
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import email_service as es  # noqa: E402

CAPTURED = {}
RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))


class _Resp:
    def __init__(self, status, data):
        self.status_code, self._data = status, data

    def json(self):
        return self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise Exception(f"HTTP {self.status_code}")


def _capturing_httpx(resp, fail_if_called=False):
    class _Client:
        def __init__(self, *a, **k):
            CAPTURED["client_kwargs"] = k

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, headers=None, json=None):
            if fail_if_called:
                raise AssertionError("HTTP call made when it should not have been")
            CAPTURED["url"] = url
            CAPTURED["headers"] = headers
            CAPTURED["payload"] = json
            return resp

    class _Mod:
        AsyncClient = _Client

    return _Mod


async def run():
    orig = (es.httpx, es.RESEND_API_KEY, es.RESEND_FROM_EMAIL, es.RESEND_REPLY_TO, es.EMAIL_FROM_NAME)

    # --- config constants -------------------------------------------------
    check("API URL is direct Resend endpoint",
          es.RESEND_API_URL == "https://api.resend.com/emails", es.RESEND_API_URL)
    sig = str(inspect.signature(es.send_email))
    check("send_email signature preserved",
          sig == "(*, to: str, subject: str, html: str, attachments: list | None = None) -> str | None", sig)

    # --- 1) payload / header shape on success -----------------------------
    CAPTURED.clear()
    es.RESEND_API_KEY, es.RESEND_FROM_EMAIL, es.RESEND_REPLY_TO = "re_k", "from@x.com", None
    es.httpx = _capturing_httpx(_Resp(200, {"id": "em_1"}))
    rid = await es.send_email(to="a@b.com", subject="Hi", html="<p>Hello</p>")
    check("success returns Resend id", rid == "em_1", rid)
    check("POST target url", CAPTURED.get("url") == es.RESEND_API_URL, CAPTURED.get("url"))
    check("Bearer auth header",
          CAPTURED["headers"].get("Authorization") == "Bearer re_k", CAPTURED["headers"].get("Authorization"))
    check("json content-type header",
          CAPTURED["headers"].get("Content-Type") == "application/json", CAPTURED["headers"].get("Content-Type"))
    check("no legacy X-Email-Key header",
          not any("email-key" in h.lower() for h in CAPTURED["headers"]), list(CAPTURED["headers"]))
    keys = set(CAPTURED["payload"])
    check("payload keys exactly from/to/subject/html (no reply_to when unset)",
          keys == {"from", "to", "subject", "html"}, sorted(keys))
    check("to is a list", CAPTURED["payload"]["to"] == ["a@b.com"], CAPTURED["payload"]["to"])
    check("from includes display name", "<from@x.com>" in CAPTURED["payload"]["from"], CAPTURED["payload"]["from"])
    check("timeout configured on client", CAPTURED["client_kwargs"].get("timeout") is not None,
          CAPTURED.get("client_kwargs"))

    # --- 2) reply_to included when configured ------------------------------
    CAPTURED.clear()
    es.RESEND_REPLY_TO = "reply@x.com"
    es.httpx = _capturing_httpx(_Resp(200, {"id": "em_2"}))
    await es.send_email(to="a@b.com", subject="Hi", html="<p>Hello</p>")
    check("reply_to added when RESEND_REPLY_TO set",
          CAPTURED["payload"].get("reply_to") == "reply@x.com", CAPTURED["payload"].get("reply_to"))
    es.RESEND_REPLY_TO = None

    # --- 3) attachments shape ---------------------------------------------
    CAPTURED.clear()
    es.httpx = _capturing_httpx(_Resp(200, {"id": "em_3"}))
    await es.send_email(to="a@b.com", subject="Hi", html="<p>Hello</p>",
                        attachments=[{"filename": "t.pdf", "content": "YmFzZTY0", "extra": "drop-me"}])
    att = CAPTURED["payload"]["attachments"]
    check("attachment normalised to {filename, content}",
          len(att) == 1 and set(att[0]) == {"filename", "content"}, att)

    # --- 4) missing config: no HTTP call, returns None ---------------------
    for label, key, frm in (("missing key", "", "from@x.com"), ("missing from", "re_k", "")):
        es.RESEND_API_KEY, es.RESEND_FROM_EMAIL = key, frm
        es.httpx = _capturing_httpx(None, fail_if_called=True)
        r = await es.send_email(to="a@b.com", subject="Hi", html="<p>Hello</p>")
        check(f"{label} -> None without HTTP", r is None, r)

    # --- 5) API error / network error -> None ------------------------------
    es.RESEND_API_KEY, es.RESEND_FROM_EMAIL = "re_k", "from@x.com"
    es.httpx = _capturing_httpx(_Resp(422, {"message": "bad"}))
    check("4xx -> None", await es.send_email(to="a@b.com", subject="Hi", html="<p>Hi</p>") is None)
    es.httpx = _capturing_httpx(_Resp(500, {"message": "boom"}))
    check("5xx -> None", await es.send_email(to="a@b.com", subject="Hi", html="<p>Hi</p>") is None)

    # --- 6) safety validation runs BEFORE any send ------------------------
    es.httpx = _capturing_httpx(None, fail_if_called=True)
    for label, subject, html in (
        ("form in html blocked", "Hi", "<form><input name='p'></form>"),
        ("credential ask blocked", "Reply with your password", "<p>hi</p>"),
        ("http link blocked", "Hi", '<a href="http://x.com/a">x.com</a>'),
        ("shortener blocked", "Hi", '<a href="https://bit.ly/abc">bit.ly</a>'),
        ("anchor spoof blocked", "Hi", '<a href="https://evil.com">paypal.com</a>'),
    ):
        try:
            await es.send_email(to="a@b.com", subject=subject, html=html)
            check(label, False, "no ValueError raised")
        except ValueError:
            check(label, True)
        except AssertionError:
            check(label, False, "HTTP called before validation")
    # validation must precede the config check too
    es.RESEND_API_KEY = ""
    try:
        await es.send_email(to="a@b.com", subject="Hi", html="<form></form>")
        check("validation precedes config check", False, "returned None instead of raising")
    except ValueError:
        check("validation precedes config check", True)

    es.httpx, es.RESEND_API_KEY, es.RESEND_FROM_EMAIL, es.RESEND_REPLY_TO, es.EMAIL_FROM_NAME = orig

    # --- 7) static: no residual Emergent email refs -----------------------
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "email_service.py")).read()
    for bad in ("EMERGENT_EMAIL_KEY", "EMAIL_BASE_URL", "integrations.emergentagent.com", "X-Email-Key"):
        check(f"no residual '{bad}' in email_service.py", bad not in src)

    # --- 8) key never exposed to frontend ---------------------------------
    live_key = os.environ.get("RESEND_API_KEY", "")
    leaked = []
    for root, _dirs, files in os.walk("/app/frontend/src"):
        for f in files:
            p = os.path.join(root, f)
            try:
                t = open(p, encoding="utf-8", errors="ignore").read()
            except OSError:
                continue
            if "RESEND_API_KEY" in t or re.search(r"re_[A-Za-z0-9_]{10,}", t) or (live_key and live_key in t):
                leaked.append(p)
    check("no Resend key/name in /app/frontend/src", not leaked, leaked)
    fe_env = "/app/frontend/.env"
    fe_txt = open(fe_env).read() if os.path.exists(fe_env) else ""
    check("no Resend key in frontend/.env", "RESEND" not in fe_txt and "re_" not in fe_txt)

    ok = all(p for _, p, _ in RESULTS)
    for name, passed, detail in RESULTS:
        print(f"[{'PASS' if passed else 'FAIL'}] {name}" + (f" -> {detail!r}" if (detail and not passed) else ""))
    print(f"\n{sum(1 for _, p, _ in RESULTS if p)}/{len(RESULTS)} checks passed")
    print("RESULT:", "ALL PASS" if ok else "FAIL")
    return ok


if __name__ == "__main__":
    raise SystemExit(0 if asyncio.run(run()) else 1)
