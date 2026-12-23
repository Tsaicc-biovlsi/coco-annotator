"""The visitor's address behind reverse proxies: TRUSTED_PROXY_HOPS entries
from the end of X-Forwarded-For, never one the visitor wrote."""
import pytest
from flask import Flask, request

# what arrives through Cloudflare and then a proxy of our own: the visitor's
# own (made-up) entry, the visitor as Cloudflare saw them, Cloudflare as our proxy saw it
CHAIN = "9.9.9.9, 203.0.113.7, 198.51.100.1"


def _seen(monkeypatch, hops, headers=None):
    from config import Config
    from webserver import trust_proxies
    monkeypatch.setattr(Config, "TRUSTED_PROXY_HOPS", hops)
    app = Flask(__name__)
    app.add_url_rule("/", view_func=lambda: f"{request.remote_addr} {request.scheme}")
    trust_proxies(app)
    return app.test_client().get("/", headers=headers or {}, environ_base={"REMOTE_ADDR": "10.0.0.5"}).get_data(as_text=True)


@pytest.mark.parametrize("hops,address", [(0, "10.0.0.5"), (1, "198.51.100.1"), (2, "203.0.113.7")])
def test_address_by_number_of_proxies(monkeypatch, hops, address):
    assert _seen(monkeypatch, hops, {"X-Forwarded-For": CHAIN}).split()[0] == address


def test_fewer_entries_than_proxies_falls_back_to_the_connection(monkeypatch):
    assert _seen(monkeypatch, 2, {"X-Forwarded-For": "203.0.113.7"}).split()[0] == "10.0.0.5"
    assert _seen(monkeypatch, 1).split()[0] == "10.0.0.5"


def test_https_is_taken_from_the_proxy_only_when_there_is_one(monkeypatch):
    assert _seen(monkeypatch, 2, {"X-Forwarded-For": CHAIN, "X-Forwarded-Proto": "https"}).split()[1] == "https"
    assert _seen(monkeypatch, 0, {"X-Forwarded-Proto": "https"}).split()[1] == "http"


def test_one_proxy_is_the_default():
    import os
    if "TRUSTED_PROXY_HOPS" in os.environ:
        pytest.skip("set for this run")
    from config import Config
    assert Config.TRUSTED_PROXY_HOPS == 1


def test_the_login_limit_counts_the_visitor_behind_two_proxies(monkeypatch):
    """With the number right, people behind the same proxies are told apart."""
    from config import Config
    from database import LoginAttemptModel
    from werkzeug.middleware.proxy_fix import ProxyFix
    from webserver import app
    LoginAttemptModel.objects.delete()
    # the running app's own ProxyFix (inside the websocket layer), as if started with 2
    layer = app.wsgi_app
    while not isinstance(layer, ProxyFix):
        layer = getattr(layer, "wsgi_app", None) or layer.app
    assert layer.x_for == Config.TRUSTED_PROXY_HOPS == 1
    monkeypatch.setattr(layer, "x_for", 2)

    def wrong(visitor):
        return app.test_client().post("/api/user/login", json={"username": "ph_" + visitor, "password": "x"},
                                      headers={"X-Forwarded-For": f"{visitor}, 198.51.100.1"})
    for _ in range(4):
        assert wrong("203.0.113.7").status_code == 400
    assert wrong("203.0.113.7").status_code == 429
    # someone else through the same proxies is not locked with them
    assert wrong("203.0.113.8").status_code == 400
    LoginAttemptModel.objects.delete()
