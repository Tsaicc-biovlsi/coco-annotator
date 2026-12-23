"""Login cookies (HTTPS only when asked for, an explicit SameSite) and which
other web sites may call the API from a browser (none unless listed)."""
import pytest
from flask import Flask

from webserver.util.passwords import hash_password

SITE = "https://tools.example.com"


def _login_cookies(app):
    from database import LoginAttemptModel, UserModel
    LoginAttemptModel.objects.delete()
    UserModel.objects(username="cookie-user").delete()
    UserModel(username="cookie-user", password=hash_password("pw"), name="c").save()
    r = app.test_client().post("/api/user/login", json={"username": "cookie-user", "password": "pw"})
    assert r.status_code == 200
    UserModel.objects(username="cookie-user").delete()
    return [c.lower() for c in r.headers.getlist("Set-Cookie")]


def test_cookie_defaults_keep_plain_http_working():
    import os
    if "COOKIE_SECURE" in os.environ or "COOKIE_SAMESITE" in os.environ:
        pytest.skip("set for this run")
    from webserver import app
    cookies = _login_cookies(app)
    assert cookies
    for cookie in cookies:
        assert "samesite=lax" in cookie and "httponly" in cookie
        assert "secure" not in cookie


def test_cookie_secure_when_asked_for(monkeypatch):
    from webserver import app
    monkeypatch.setitem(app.config, "SESSION_COOKIE_SECURE", True)
    monkeypatch.setitem(app.config, "REMEMBER_COOKIE_SECURE", True)
    monkeypatch.setitem(app.config, "SESSION_COOKIE_SAMESITE", "Strict")
    cookies = _login_cookies(app)
    assert cookies and all("secure" in c and "samesite=strict" in c for c in cookies)


def test_config_names_reach_flask_and_flask_login():
    from config import Config
    for name in ("SESSION_COOKIE_SECURE", "REMEMBER_COOKIE_SECURE"):
        assert getattr(Config, name) in (True, False)
    assert Config.SESSION_COOKIE_SAMESITE == Config.REMEMBER_COOKIE_SAMESITE
    assert Config.SESSION_COOKIE_HTTPONLY is True and Config.REMEMBER_COOKIE_HTTPONLY is True


@pytest.mark.parametrize("value,expected", [
    ("", "Lax"), ("lax", "Lax"), ("STRICT", "Strict"), (" none ", "None"), ("nonsense", "Lax")])
def test_samesite_values(value, expected):
    from config.config import _cookie_samesite
    assert _cookie_samesite(value) == expected


@pytest.mark.parametrize("value,expected", [
    ("", []), ("  ", []), (SITE, [SITE]), (f"{SITE}/ , http://10.0.0.8:8080", [SITE, "http://10.0.0.8:8080"]),
    ("*", ["*"]), (f"{SITE},*", ["*"])])
def test_cors_origin_list(value, expected):
    from config.config import _cors_origins
    assert _cors_origins(value) == expected


def _other_site(origins, origin=SITE):
    from webserver import allow_other_sites
    app = Flask(__name__)
    app.add_url_rule("/api/x", view_func=lambda: "ok")
    allow_other_sites(app, origins)
    r = app.test_client().get("/api/x", headers={"Origin": origin})
    assert r.status_code == 200  # (CORS never refuses the request itself)
    return r.headers.get("Access-Control-Allow-Origin")


def test_no_other_site_by_default():
    import os
    if "CORS_ORIGINS" in os.environ:
        pytest.skip("set for this run")
    from config import Config
    from webserver import app
    assert Config.CORS_ORIGINS == []
    assert _other_site([]) is None
    for path in ("/api/info/", "/api/user/", "/"):
        r = app.test_client().get(path, headers={"Origin": SITE})
        assert "Access-Control-Allow-Origin" not in r.headers
    r = app.test_client().options("/api/user/login", headers={
        "Origin": SITE, "Access-Control-Request-Method": "POST"})
    assert "Access-Control-Allow-Origin" not in r.headers


def test_only_listed_sites_are_allowed():
    assert _other_site([SITE]) == SITE
    assert _other_site([SITE], "https://elsewhere.example.com") is None
    assert _other_site(["*"], "https://elsewhere.example.com") in ("*", "https://elsewhere.example.com")


def test_same_site_pages_and_training_servers_need_no_cors():
    """Requests without an Origin of another site (the site's own pages,
    a training server's requests, a script) are answered as before."""
    from webserver import app
    c = app.test_client()
    assert c.get("/api/info/").status_code == 200
    # a training server with a wrong token is refused by the token, not by CORS
    r = c.post("/api/worker/hello", json={}, headers={"X-Worker-Token": "cw_wrong"})
    assert r.status_code in (401, 403, 404)
