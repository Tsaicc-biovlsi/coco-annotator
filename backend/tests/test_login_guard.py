"""Wrong passwords in a row lock logging in for a while (per account name and per address)."""
import datetime

import pytest

from webserver.util.passwords import hash_password


@pytest.fixture(autouse=True)
def clean():
    from database import LoginAttemptModel
    LoginAttemptModel.objects.delete()
    yield
    LoginAttemptModel.objects.delete()


def _user(username, password="correct-horse"):
    from database import UserModel
    UserModel.objects(username=username).delete()
    UserModel(username=username, password=hash_password(password), name=username).save()


def _try(username, password, ip="203.0.113.5"):
    """A login as the reverse proxy passes it on (ProxyFix reads X-Forwarded-For)."""
    from webserver import app
    return app.test_client().post("/api/user/login", json={"username": username, "password": password},
                                  headers={"X-Forwarded-For": ip})


def test_account_locks_after_five_wrong_passwords_whatever_the_address():
    _user("lg_alice")
    for i in range(4):
        r = _try("lg_alice", "wrong", ip=f"198.51.100.{i}")
        assert r.status_code == 400, r.data
    r = _try("lg_alice", "wrong", ip="198.51.100.9")
    assert r.status_code == 429
    body = r.get_json()
    assert body["code"] == "locked" and 0 < body["retry_after"] <= 15 * 60
    assert r.headers["Retry-After"] == str(body["retry_after"])
    assert "15 minute" in body["message"]
    # the right password does not get in either, from anywhere
    r = _try("lg_alice", "correct-horse", ip="198.51.100.77")
    assert r.status_code == 429 and r.get_json()["retry_after"] > 0
    # other accounts from other addresses are not affected
    _user("lg_bob")
    assert _try("lg_bob", "correct-horse", ip="198.51.100.78").status_code == 200


def test_address_locks_across_account_names():
    for i in range(4):
        assert _try(f"lg_guess{i}", "wrong", ip="203.0.113.50").status_code == 400
    assert _try("lg_guess4", "wrong", ip="203.0.113.50").status_code == 429
    _user("lg_carol")
    assert _try("lg_carol", "correct-horse", ip="203.0.113.50").status_code == 429
    # the same account from elsewhere still works
    assert _try("lg_carol", "correct-horse", ip="203.0.113.51").status_code == 200


def test_address_is_the_one_the_proxy_reports_not_one_the_client_claims():
    # the client puts a made-up address first; the proxy appends the real one
    from webserver import app
    for i in range(5):
        r = app.test_client().post("/api/user/login", json={"username": f"lg_spoof{i}", "password": "x"},
                                   headers={"X-Forwarded-For": f"10.9.9.{i}, 203.0.113.60"})
    assert r.status_code == 429
    assert _try("lg_other", "x", ip="203.0.113.60").status_code == 429


def test_success_starts_the_count_again():
    _user("lg_dave")
    for _ in range(4):
        assert _try("lg_dave", "wrong").status_code == 400
    assert _try("lg_dave", "correct-horse").status_code == 200
    for _ in range(4):
        assert _try("lg_dave", "wrong").status_code == 400
    assert _try("lg_dave", "correct-horse").status_code == 200


def test_unknown_account_answers_like_a_wrong_password():
    _user("lg_real")
    seen = []
    for name, ip in (("lg_real", "203.0.113.70"), ("lg_nobody", "203.0.113.71")):
        answers = []
        for _ in range(6):
            r = _try(name, "wrong", ip=ip)
            body = r.get_json()
            body.pop("retry_after", None)
            answers.append((r.status_code, body))
        seen.append(answers)
    assert seen[0] == seen[1]
    assert [a[0] for a in seen[0]] == [400, 400, 400, 400, 429, 429]


def test_lock_ends_and_old_failures_are_forgotten():
    from database import LoginAttemptModel
    _user("lg_erin")
    for _ in range(5):
        _try("lg_erin", "wrong", ip="203.0.113.80")
    assert _try("lg_erin", "correct-horse", ip="203.0.113.80").status_code == 429
    past = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None) - datetime.timedelta(minutes=16)
    LoginAttemptModel.objects.update(set__locked_until=past + datetime.timedelta(minutes=15), set__last=past)
    assert _try("lg_erin", "wrong", ip="203.0.113.80").status_code == 400   # counted as the first again
    assert LoginAttemptModel.objects(key="ip:203.0.113.80").first().failures == 1
    assert _try("lg_erin", "correct-horse", ip="203.0.113.80").status_code == 200
    assert LoginAttemptModel.objects.count() == 0


def test_limits_come_from_the_settings(monkeypatch):
    from config import Config
    monkeypatch.setattr(Config, "LOGIN_MAX_FAILURES", 2)
    monkeypatch.setattr(Config, "LOGIN_LOCK_MINUTES", 1)
    assert _try("lg_cfg", "wrong", ip="203.0.113.90").status_code == 400
    r = _try("lg_cfg", "wrong", ip="203.0.113.90")
    assert r.status_code == 429 and r.get_json()["retry_after"] == 60
    monkeypatch.setattr(Config, "LOGIN_MAX_FAILURES", 0)   # off
    assert _try("lg_cfg", "wrong", ip="203.0.113.90").status_code == 400


def test_basic_auth_is_limited_too():
    import base64
    from flask import request
    from webserver import app
    from webserver.authentication import load_user_from_request
    _user("lg_basic")

    def user(password, ip="203.0.113.95"):
        token = base64.b64encode(f"lg_basic:{password}".encode()).decode()
        with app.test_request_context("/api/user/", headers={"Authorization": "Basic " + token},
                                      environ_base={"REMOTE_ADDR": ip}):
            return load_user_from_request(request)
    assert user("correct-horse").username == "lg_basic"
    for _ in range(5):
        assert user("wrong") is None
    assert user("correct-horse") is None
    assert user("correct-horse", ip="203.0.113.96") is None   # the account is locked
