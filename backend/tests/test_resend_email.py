"""Regression tests for the direct Resend transport in email_service.send_email.
Covers: successful send, missing configuration, and Resend API error.
Run: python tests/test_resend_email.py"""
import asyncio
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import email_service as es


class _Resp:
    def __init__(self, status, data):
        self.status_code, self._data = status, data

    def json(self):
        return self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise Exception(f"HTTP {self.status_code}")


def _fake_httpx(resp=None, fail_if_called=False):
    class _Client:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, headers=None, json=None):
            if fail_if_called:
                raise AssertionError("HTTP should not be called when config is missing")
            # sanity: never leak nor mis-send
            assert url == es.RESEND_API_URL
            assert headers["Authorization"].startswith("Bearer ")
            assert json["from"] and json["to"] == ["a@b.com"]
            return resp

    class _Mod:
        AsyncClient = _Client
    return _Mod


async def _run():
    results = []
    orig_httpx = es.httpx
    orig_key, orig_from = es.RESEND_API_KEY, es.RESEND_FROM_EMAIL

    # 1) success -> returns Resend email id
    es.RESEND_API_KEY, es.RESEND_FROM_EMAIL = "re_test", "from@x.com"
    es.httpx = _fake_httpx(resp=_Resp(200, {"id": "em_abc123"}))
    r1 = await es.send_email(to="a@b.com", subject="Hi", html="<p>Hello</p>")
    results.append(("success returns id", r1 == "em_abc123", r1))

    # 2) missing configuration -> returns None, no HTTP call
    es.RESEND_API_KEY = ""
    es.httpx = _fake_httpx(fail_if_called=True)
    r2 = await es.send_email(to="a@b.com", subject="Hi", html="<p>Hello</p>")
    results.append(("missing config returns None", r2 is None, r2))

    # 3) Resend API error -> returns None (safe)
    es.RESEND_API_KEY, es.RESEND_FROM_EMAIL = "re_test", "from@x.com"
    es.httpx = _fake_httpx(resp=_Resp(401, {"message": "invalid api key"}))
    r3 = await es.send_email(to="a@b.com", subject="Hi", html="<p>Hello</p>")
    results.append(("api error returns None", r3 is None, r3))

    es.httpx, es.RESEND_API_KEY, es.RESEND_FROM_EMAIL = orig_httpx, orig_key, orig_from

    ok = all(passed for _, passed, _ in results)
    for name, passed, val in results:
        print(f"[{'PASS' if passed else 'FAIL'}] {name} (got {val!r})")
    print("\nRESULT:", "ALL PASS ✅" if ok else "FAIL ❌")
    return ok


if __name__ == "__main__":
    raise SystemExit(0 if asyncio.run(_run()) else 1)
