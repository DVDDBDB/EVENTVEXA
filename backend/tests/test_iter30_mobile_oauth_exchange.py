# Iteration 30: Android Google mobile OAuth exchange - safe invalid-code checks + mobile static contracts
import json
import os
import re
import pytest
import requests

PREVIEW = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
PROD = "https://eventvexa.com"
MOBILE = "/app/mobile"


def _read(p):
    with open(os.path.join(MOBILE, p)) as f:
        return f.read()


# Backend: malformed / missing codes rejected safely (no real code consumed)
@pytest.mark.parametrize("base", [PROD, PREVIEW])
def test_exchange_rejects_dummy_code(base):
    if not base:
        pytest.skip("no base url")
    r = requests.post(f"{base}/api/auth/google/mobile/exchange", json={"code": "TEST_invalid_dummy_code"}, timeout=20)
    assert r.status_code in (400, 422), r.text
    assert "token" not in r.text


@pytest.mark.parametrize("base", [PROD, PREVIEW])
def test_exchange_rejects_missing_code(base):
    if not base:
        pytest.skip("no base url")
    r = requests.post(f"{base}/api/auth/google/mobile/exchange", json={}, timeout=20)
    assert r.status_code == 422


# Mobile config
def test_app_json_package_scheme_intent():
    cfg = json.loads(_read("app.json"))["expo"]
    assert cfg["scheme"] == "eventra"
    assert cfg["android"]["package"] == "com.emergent.tickerphoneapp.a3laqn"
    f = cfg["android"]["intentFilters"][0]
    assert f["action"] == "VIEW" and set(f["category"]) == {"BROWSABLE", "DEFAULT"}
    assert {"scheme": "eventra", "host": "oauth"} in f["data"]


def test_handler_mounted_inside_auth_provider():
    s = _read("App.js")
    assert s.index("<AuthProvider>") < s.index("<MobileGoogleOAuthLinkHandler") < s.index("</AuthProvider>")


def test_handler_uses_linking_with_parse():
    """react-native Linking has NO parse(); handler must use expo-linking for Linking.parse."""
    s = _read("src/components/MobileGoogleOAuthLinkHandler.js")
    assert "Linking.parse(" in s
    rn_import = re.search(r'import\s*\{[^}]*\bLinking\b[^}]*\}\s*from\s*"react-native"', s)
    assert rn_import is None, "Linking imported from react-native: Linking.parse is undefined -> TypeError, exchange never runs"


def test_handler_has_listeners_and_logs():
    s = _read("src/components/MobileGoogleOAuthLinkHandler.js")
    for needle in ["getInitialURL()", 'addEventListener("url"', "dismissBrowser", "googleMobileExchange(code)",
                   "deep link received", "code parsed", "request started", "request completed", "navigation completed"]:
        assert needle in s, needle


def test_auth_context_exchange_uses_apply_auth():
    s = _read("src/context/AuthContext.js")
    assert re.search(r'api\.post\("/auth/google/mobile/exchange",\s*\{\s*code\s*\}\);\s*return applyAuth\(data\)', s)
