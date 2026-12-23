"""Wrong passwords lock logging in for a while: one address at one account
(5 in a row), and one address altogether (20, whatever the accounts)."""
import datetime

import pytest

from webserver.util.passwords import hash_password

A, B = "203.0.113.5", "203.0.113.6"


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


def _try(username, password, ip=A):
    """A login as the reverse proxy passes it on (ProxyFix reads X-Forwarded-For)."""
    from webserver import app
    return app.test_client().post("/api/user/login", json={"username": username, "password": password},
                                  headers={"X-Forwarded-For": ip})


def _age(minutes):
    """As if everything counted so far had happened this long ago."""
    from database import LoginAttemptModel
    delta = datetime.timedelta(minutes=minutes)
    for row in LoginAttemptModel.objects:
        changes = {f"set__{f}": getattr(row, f) - delta for f in ("first", "last", "locked_until") if getattr(row, f)}
        LoginAttemptModel.objects(key=row.key).update(**changes)


# ------------------------------------------------ one address at one account

def test_five_wrong_in_a_row_lock_that_address_at_that_account_only():
    _user("lg_alice")
    _user("lg_bob")
    for _ in range(4):
        assert _try("lg_alice", "wrong").status_code == 400
    r = _try("lg_alice", "wrong")
    assert r.status_code == 429
    body = r.get_json()
    assert body["code"] == "locked" and body["scope"] == "account" and body["retry_after"] == 15 * 60
    assert r.headers["Retry-After"] == "900" and "15 minute" in body["message"]
    # from that address not even the right password gets in to that account
    r = _try("lg_alice", "correct-horse")
    assert r.status_code == 429 and r.get_json()["scope"] == "account"
    # the same account from another address: not affected
    assert _try("lg_alice", "correct-horse", ip=B).status_code == 200
    # another account from the locked address: not affected
    assert _try("lg_bob", "correct-horse").status_code == 200


def test_nobody_can_lock_someone_else_out():
    """Wrong passwords for an account, from as many addresses as one likes,
    do not stop its owner logging in from their own."""
    _user("lg_victim")
    for i in range(10):
        for _ in range(6):
            _try("lg_victim", "wrong", ip=f"198.51.100.{i}")
    assert _try("lg_victim", "wrong", ip="198.51.100.3").status_code == 429     # the guessers are locked
    assert _try("lg_victim", "correct-horse", ip="192.0.2.44").status_code == 200  # the owner is not


def test_people_sharing_an_address_do_not_lock_each_other():
    for name in ("lg_s1", "lg_s2", "lg_s3", "lg_s4"):
        _user(name)
    # three of them mistype a few times each (9 failures from the one address)
    for name in ("lg_s1", "lg_s2", "lg_s3"):
        for _ in range(3):
            assert _try(name, "wrong").status_code == 400
    for name in ("lg_s1", "lg_s2", "lg_s3", "lg_s4"):
        assert _try(name, "correct-horse").status_code == 200


def test_success_starts_the_count_for_the_account_again():
    _user("lg_dave")
    for _ in range(2):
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
            answers.append((r.status_code, r.get_json()))
        seen.append(answers)
    assert seen[0] == seen[1]
    assert [a[0] for a in seen[0]] == [400, 400, 400, 400, 429, 429]


def test_the_account_lock_ends_and_old_failures_are_forgotten():
    from database import LoginAttemptModel
    _user("lg_erin")
    for _ in range(5):
        _try("lg_erin", "wrong")
    assert _try("lg_erin", "correct-horse").status_code == 429
    _age(16)
    assert _try("lg_erin", "wrong").status_code == 400      # counted as the first again
    assert LoginAttemptModel.objects(key__startswith="pair:").first().failures == 1
    assert _try("lg_erin", "correct-horse").status_code == 200
    assert LoginAttemptModel.objects(key__startswith="pair:").count() == 0


# ------------------------------------------------ one address altogether

def test_twenty_wrong_from_one_address_lock_the_address():
    _user("lg_carol")
    # spread over accounts, so no single account reaches five
    for i in range(19):
        assert _try(f"lg_guess{i % 7}", "wrong").status_code == 400, i
    r = _try("lg_guess0", "wrong")
    assert r.status_code == 429 and r.get_json()["scope"] == "ip" and r.get_json()["retry_after"] == 900
    # everything from that address is refused, the right password too
    r = _try("lg_carol", "correct-horse")
    assert r.status_code == 429 and r.get_json()["scope"] == "ip"
    # the same account from elsewhere still works
    assert _try("lg_carol", "correct-horse", ip=B).status_code == 200
    _age(16)
    assert _try("lg_carol", "correct-horse").status_code == 200


def test_a_success_does_not_clear_the_count_for_the_address():
    """Or one account of their own would let someone guess at the others for ever."""
    _user("lg_own")
    for i in range(19):
        assert _try(f"lg_target{i}", "wrong").status_code == 400
        assert _try("lg_own", "correct-horse").status_code == 200
    assert _try("lg_target19", "wrong").status_code == 429
    assert _try("lg_own", "correct-horse").status_code == 429


def test_the_count_for_the_address_starts_again_after_the_period():
    """Twenty within the period, not twenty ever: a shared address with the
    odd mistake now and then is never locked."""
    for i in range(15):
        assert _try(f"lg_slow{i}", "wrong").status_code == 400
    _age(16)
    for i in range(15, 30):
        assert _try(f"lg_slow{i}", "wrong").status_code == 400


def test_address_is_the_one_the_proxy_reports_not_one_the_client_claims():
    # the client puts a made-up address first; the proxy appends the real one
    from webserver import app
    for i in range(5):
        r = app.test_client().post("/api/user/login", json={"username": "lg_spoof", "password": "x"},
                                   headers={"X-Forwarded-For": f"10.9.9.{i}, 203.0.113.60"})
    assert r.status_code == 429
    assert _try("lg_spoof", "x", ip="203.0.113.60").status_code == 429


# ------------------------------------------------ settings

def test_each_limit_has_its_own_setting(monkeypatch):
    from config import Config
    assert (Config.LOGIN_MAX_FAILURES, Config.LOGIN_MAX_FAILURES_IP, Config.LOGIN_LOCK_MINUTES) == (5, 20, 15)
    monkeypatch.setattr(Config, "LOGIN_MAX_FAILURES", 2)
    monkeypatch.setattr(Config, "LOGIN_MAX_FAILURES_IP", 3)
    monkeypatch.setattr(Config, "LOGIN_LOCK_MINUTES", 1)
    assert _try("lg_cfg", "wrong").status_code == 400
    r = _try("lg_cfg", "wrong")
    assert r.status_code == 429 and r.get_json() == {**r.get_json(), "scope": "account", "retry_after": 60}
    r = _try("lg_cfg2", "wrong")                              # the third from this address
    assert r.status_code == 429 and r.get_json()["scope"] == "ip"

    # each can be turned off by itself
    from database import LoginAttemptModel
    LoginAttemptModel.objects.delete()
    monkeypatch.setattr(Config, "LOGIN_MAX_FAILURES", 0)
    assert [_try("lg_cfg", "wrong").status_code for _ in range(3)] == [400, 400, 429]   # only the address's
    LoginAttemptModel.objects.delete()
    monkeypatch.setattr(Config, "LOGIN_MAX_FAILURES", 2)
    monkeypatch.setattr(Config, "LOGIN_MAX_FAILURES_IP", 0)
    assert [_try("lg_cfg", "wrong").status_code for _ in range(2)] == [400, 429]
    assert [_try(f"lg_cfg_other{i}", "wrong").status_code for i in range(5)] == [400] * 5


# ------------------------------------------------ HTTP Basic

def _basic(username, password, ip):
    import base64
    from flask import request
    from webserver import app
    from webserver.authentication import load_user_from_request
    token = base64.b64encode(f"{username}:{password}".encode()).decode()
    with app.test_request_context("/api/user/", headers={"Authorization": "Basic " + token},
                                  environ_base={"REMOTE_ADDR": ip}):
        return load_user_from_request(request)


def test_basic_auth_follows_the_same_rules():
    _user("lg_basic")
    _user("lg_basic2")
    assert _basic("lg_basic", "correct-horse", A).username == "lg_basic"
    for _ in range(5):
        assert _basic("lg_basic", "wrong", A) is None
    assert _basic("lg_basic", "correct-horse", A) is None                     # this address, this account
    assert _basic("lg_basic", "correct-horse", B).username == "lg_basic"      # the account from elsewhere
    assert _basic("lg_basic2", "correct-horse", A).username == "lg_basic2"    # another account from here
    # and the login page sees the same lock
    assert _try("lg_basic", "correct-horse", ip=A).status_code == 429

    # twenty from one address in all
    for i in range(15):
        _basic(f"lg_basic_guess{i}", "wrong", A)
    assert _basic("lg_basic2", "correct-horse", A) is None
    assert _basic("lg_basic2", "correct-horse", B).username == "lg_basic2"
