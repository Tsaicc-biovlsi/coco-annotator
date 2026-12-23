"""Disk space for admins: how full the disks are, and what exports, training
results and backups take. Measuring only: nothing is deleted."""
import os
from collections import namedtuple

import pytest

from webserver.util.passwords import hash_password

Usage = namedtuple("Usage", "total used free")


def _login(username, **fields):
    from database import LoginAttemptModel, UserModel
    from webserver import app
    LoginAttemptModel.objects.delete()
    UserModel.objects(username=username).delete()
    UserModel(username=username, password=hash_password("pw"), name=username, **fields).save()
    c = app.test_client()
    assert c.post("/api/user/login", json={"username": username, "password": "pw"}).status_code == 200
    return c


def _write(path, size):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(b"x" * size)


@pytest.fixture
def folders(tmp_path, monkeypatch):
    """Models and backups folders of known sizes; datasets is the tests' own."""
    from config import Config
    from webserver.util import storage
    models, backups = tmp_path / "models", tmp_path / "backups"
    _write(str(models / ".training" / "run-1" / "weights" / "last.pt"), 3000)
    _write(str(models / ".training" / "eval-2" / "plot.png"), 500)
    _write(str(models / "trained" / "a.pt"), 700)
    _write(str(models / "base.pt"), 99999)          # not a training result
    _write(str(backups / "coco-1.archive.gz"), 1200)
    _write(str(backups / "coco-2.archive.gz"), 800)
    monkeypatch.setattr(Config, "MODELS_DIRECTORY", str(models))
    monkeypatch.setattr(Config, "BACKUP_DIRECTORY", str(backups))
    monkeypatch.setitem(storage._cache, "value", None)
    return {"models": str(models), "backups": str(backups)}


def _disk(monkeypatch, used, total=1000):
    from webserver.util import storage
    monkeypatch.setattr(storage.shutil, "disk_usage", lambda path: Usage(total, used, total - used))


def test_only_admins(folders):
    plain = _login("st_plain")
    assert plain.get("/api/admin/storage").status_code == 401
    assert plain.get("/api/admin/storage/level").status_code == 401
    admin = _login("st_admin", is_admin=True)
    assert admin.get("/api/admin/storage").status_code == 200
    assert admin.get("/api/admin/storage/level").status_code == 200


def test_sizes_of_exports_training_and_backups(folders, dataset_directory):
    from database import DatasetModel
    admin = _login("st_admin", is_admin=True)
    ds = admin.post("/api/dataset/", json={"name": "st_sizes"}).get_json()["id"]
    directory = DatasetModel.objects(id=ds).first().directory
    before = admin.get("/api/admin/storage?refresh=1").get_json()["usage"]["exports"]
    _write(os.path.join(directory, ".exports", "coco-1.json"), 4000)
    _write(os.path.join(directory, ".exports", "yolo-2.zip"), 6000)
    _write(os.path.join(directory, "image.jpg"), 12345)   # an image is not an export

    # kept for a few minutes: the same numbers until asked to measure again
    assert admin.get("/api/admin/storage").get_json()["usage"]["exports"] == before
    body = admin.get("/api/admin/storage?refresh=1").get_json()
    usage = body["usage"]
    assert usage["exports"]["bytes"] - before["bytes"] == 10000
    assert usage["exports"]["files"] - before["files"] == 2
    assert usage["training"] == {"bytes": 3500, "files": 2}
    assert usage["trained_models"] == {"bytes": 700, "files": 1}
    assert usage["backups"] == {"bytes": 2000, "files": 2}
    assert body["measured_at"] > 0

    # measuring removed nothing
    assert sorted(os.listdir(os.path.join(directory, ".exports"))) == ["coco-1.json", "yolo-2.zip"]
    assert sorted(os.listdir(folders["backups"])) == ["coco-1.archive.gz", "coco-2.archive.gz"]
    assert os.path.isfile(os.path.join(folders["models"], ".training", "run-1", "weights", "last.pt"))


@pytest.mark.parametrize("used,level", [(100, "ok"), (849, "ok"), (850, "warning"), (949, "warning"),
                                        (950, "critical"), (1000, "critical")])
def test_levels_at_85_and_95_percent(folders, monkeypatch, used, level):
    _disk(monkeypatch, used)
    admin = _login("st_admin", is_admin=True)
    body = admin.get("/api/admin/storage/level").get_json()
    assert body["level"] == level
    assert body["warn_percent"] == 85 and body["critical_percent"] == 95
    assert "usage" not in body          # this one reads no folders
    assert admin.get("/api/admin/storage").get_json()["level"] == level
    disks = body["disks"]
    assert sorted(f for d in disks for f in d["folders"]) == ["backups", "datasets", "models"]
    assert all(d["level"] == level and d["percent"] == used / 10 for d in disks)
    assert all(d["used"] == used and d["free"] == 1000 - used and d["total"] == 1000 for d in disks)


def test_folders_on_one_disk_are_one_entry(folders):
    from webserver.util import storage
    # models and backups are both under the test's temporary folder
    disk = next(d for d in storage.disks()["disks"] if "models" in d["folders"])
    assert "backups" in disk["folders"]


def test_a_folder_that_is_not_there_is_said_so(folders, monkeypatch):
    from config import Config
    monkeypatch.setattr(Config, "BACKUP_DIRECTORY", os.path.join(folders["backups"], "nowhere"))
    admin = _login("st_admin", is_admin=True)
    body = admin.get("/api/admin/storage?refresh=1").get_json()
    assert body["missing"] == ["backups"]
    assert body["usage"]["backups"] == {"bytes": 0, "files": 0}


def test_container_logs_are_limited_in_every_compose_file():
    import yaml
    root = os.path.join(os.path.dirname(__file__), "..", "..")
    files = [f for f in os.listdir(root) if f.startswith("docker-compose") and f.endswith(".yml")]
    if not files:
        pytest.skip("the compose files are not next to the backend here")
    assert len(files) >= 4
    for name in files:
        with open(os.path.join(root, name)) as f:
            services = yaml.safe_load(f)["services"]
        for service, config in services.items():
            assert config.get("logging") == {"driver": "json-file",
                                             "options": {"max-size": "20m", "max-file": "5"}}, (name, service)
