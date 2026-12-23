"""Ultralytics / PyTorch versions: pinned here, the same on the other
training servers, and a trainer that differs is pointed out."""
import datetime
import os
import re

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _read(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as fp:
        return fp.read()


def test_ultralytics_and_torch_are_pinned_to_exact_versions():
    from trainer import versions
    pins = versions.pinned()
    assert set(pins) == {"ultralytics", "torch", "torchvision"}
    for package, version in pins.items():
        assert re.fullmatch(r"\d+\.\d+\.\d+", version), (package, version)
    text = _read("backend/requirements-sam.txt")
    for package in pins:   # and no open-ended requirement of them is left
        assert not re.search(rf"^{package}\s*(>=|>|~=|$)", text, re.M), package


def test_other_training_servers_use_the_image_of_the_same_version():
    from trainer import versions
    compose = _read("docker-compose.worker.yml")
    m = re.search(r"image:\s*\$\{WORKER_IMAGE:-ultralytics/ultralytics:([^}\s]+)\}", compose)
    assert m, "the worker's default image"
    assert m.group(1) == versions.pinned()["ultralytics"]
    assert "ultralytics/ultralytics:latest" not in compose


def test_the_cpu_build_installs_the_pinned_torch():
    dockerfile = _read("Dockerfile")
    assert "download.pytorch.org/whl/cpu torch torchvision" not in dockerfile
    assert "grep -E '^(torch|torchvision)==' requirements-sam.txt" in dockerfile


def test_readme_says_how_to_upgrade_both_together():
    readme = _read("README.md")
    assert "升級 Ultralytics 與 PyTorch" in readme
    assert "requirements-sam.txt" in readme and "docker-compose.worker.yml" in readme


@pytest.mark.parametrize("theirs,site,expected", [
    ("8.4.231", "8.4.175", True),
    ("8.4.175", "8.4.175", False),
    ("8.4.175+local", "8.4.175", False),     # a build tag is not another version
    ("", "8.4.175", False),                  # not reported (offline, never seen)
    (None, "8.4.175", False),
    ("8.4.175", None, False),                # the site's is not known
])
def test_differs(theirs, site, expected):
    from trainer import versions
    assert versions.differs(theirs, site) is expected


def test_site_version_is_the_installed_one_or_its_own_trainers(monkeypatch):
    from trainer import versions
    trainers = [{"kind": "remote", "version": "9.9.9"}, {"kind": "local", "version": "8.4.175"}]
    monkeypatch.setattr(versions, "installed", lambda package="ultralytics": "8.4.100")
    assert versions.site_version(trainers) == "8.4.100"
    monkeypatch.setattr(versions, "installed", lambda package="ultralytics": None)
    assert versions.site_version(trainers) == "8.4.175"
    assert versions.site_version([{"kind": "remote", "version": "9.9.9"}]) is None


def test_training_page_is_told_which_trainer_differs(monkeypatch):
    from database import TrainerStatusModel, TrainWorkerModel, UserModel
    from trainer import versions
    from webserver import app
    from webserver.util.passwords import hash_password
    monkeypatch.setattr(versions, "installed", lambda package="ultralytics": "8.4.175")
    TrainerStatusModel.objects.delete()
    TrainWorkerModel.objects.delete()
    now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    TrainerStatusModel(key="main", kind="local", seen_at=now, version="8.4.175",
                       catalog={"torch": "2.14.1+cu130"}).save()
    for name, version in (("gpu2", "8.4.231"), ("gpu3", "8.4.175"), ("gpu4", "")):
        TrainWorkerModel(name=name, token_hash="x").save()
        TrainerStatusModel(key=name, kind="remote", seen_at=now, version=version).save()
    UserModel.objects(username="ver_admin").delete()
    UserModel(username="ver_admin", password=hash_password("pw"), name="a", is_admin=True).save()
    client = app.test_client()
    assert client.post("/api/user/login", json={"username": "ver_admin", "password": "pw"}).status_code == 200
    try:
        status = client.get("/api/train/status").get_json()
        assert status["site_version"] == "8.4.175"
        rows = {t["name"]: t for t in status["trainers"]}
        assert {name: row["version_differs"] for name, row in rows.items()} == {
            "main": False, "gpu2": True, "gpu3": False, "gpu4": False}
        assert rows["main"]["torch"] == "2.14.1+cu130" and rows["gpu2"]["torch"] == ""
    finally:
        TrainerStatusModel.objects.delete()
        TrainWorkerModel.objects.delete()
