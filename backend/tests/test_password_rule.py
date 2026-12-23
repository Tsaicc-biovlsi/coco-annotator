"""One rule for new passwords (at least 8 characters) at every place one is set."""
import pytest

from webserver.util.passwords import MIN_PASSWORD_LENGTH, hash_password, password_problem

pytestmark = pytest.mark.order(-1)

SHORT, LONG = "seven77", "eight888"


def _admin(username="pr_admin"):
    from database import LoginAttemptModel, UserModel
    from webserver import app
    LoginAttemptModel.objects.delete()
    UserModel.objects(username=username).delete()
    # an account from before the rule: its short password keeps working
    UserModel(username=username, password=hash_password("pw"), name=username, is_admin=True).save()
    c = app.test_client()
    assert c.post("/api/user/login", json={"username": username, "password": "pw"}).status_code == 200
    return c


def _too_short(response):
    body = response.get_json()
    return (response.status_code == 400 and body["code"] == "too_short"
            and body["min_length"] == 8 and "8 characters" in body["message"])


def test_the_rule():
    assert MIN_PASSWORD_LENGTH == 8
    assert password_problem(SHORT) and password_problem("") and password_problem(None)
    assert password_problem(LONG) is None
    assert password_problem("密碼密碼密碼密碼") is None   # characters, not bytes


def test_the_page_is_told_the_rule(client):
    assert client.get("/api/info/").get_json()["password_min_length"] == 8


def test_register(monkeypatch):
    from config import Config
    from database import UserModel
    from webserver import app
    monkeypatch.setattr(Config, "ALLOW_REGISTRATION", True)
    UserModel.objects(username__in=["pr_new"]).delete()
    c = app.test_client()
    assert _too_short(c.post("/api/user/register", json={"username": "pr_new", "password": SHORT}))
    assert UserModel.objects(username="pr_new").first() is None
    assert c.post("/api/user/register", json={"username": "pr_new", "password": LONG}).status_code == 200


def test_change_own_password():
    c = _admin("pr_self")
    assert _too_short(c.post("/api/user/password", json={"password": "pw", "new_password": SHORT}))
    assert c.post("/api/user/password", json={"password": "pw", "new_password": LONG}).status_code == 200


def test_admin_creates_and_resets():
    from database import UserModel
    from webserver.util.passwords import check_password
    c = _admin()
    UserModel.objects(username="pr_made").delete()
    assert _too_short(c.post("/api/admin/user/", json={"username": "pr_made", "password": "x"}))
    assert _too_short(c.post("/api/admin/user/", json={"username": "pr_made", "password": SHORT}))
    assert UserModel.objects(username="pr_made").first() is None
    assert c.post("/api/admin/user/", json={"username": "pr_made", "password": LONG}).status_code == 200

    assert _too_short(c.patch("/api/admin/user/pr_made", json={"name": "Renamed", "password": SHORT}))
    user = UserModel.objects(username="pr_made").first()
    assert check_password(user.password, LONG) and user.name != "Renamed"   # nothing changed
    assert c.patch("/api/admin/user/pr_made", json={"password": "another-one"}).status_code == 200
    # no password given: the others can still be edited
    assert c.patch("/api/admin/user/pr_made", json={"name": "Renamed", "password": ""}).status_code == 200


def test_bulk_accounts():
    from database import UserModel
    c = _admin()
    UserModel.objects(username__in=["P11111111", "P22222222", "P33333333"]).delete()
    body = c.post("/api/admin/users/bulk", json={"users": [
        {"username": "P11111111", "password": SHORT},
        {"username": "P22222222", "password": LONG},
        {"username": "P33333333"},
    ]}).get_json()
    assert body["invalid"] == [{"username": "P11111111", "reason": "password"}]
    made = {u["username"]: u["password"] for u in body["created"]}
    assert set(made) == {"P22222222", "P33333333"} and made["P22222222"] == LONG
    assert password_problem(made["P33333333"]) is None   # the generated ones follow it too
    assert UserModel.objects(username="P11111111").first() is None
