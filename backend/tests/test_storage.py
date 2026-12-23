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


# ---- the list of export files, and deleting several at once ----

_numbers = iter(range(1, 1000))


@pytest.fixture
def exports(folders, dataset_directory):
    """Three exports of one dataset: COCO, YOLO detect, YOLO segment."""
    from database import DatasetModel, EvalRunModel, ExportModel, TrainRunModel
    ExportModel.objects.delete()
    TrainRunModel.objects.delete()
    EvalRunModel.objects.delete()
    admin = _login("st_admin", is_admin=True)
    # (a deleted dataset keeps its name in the trash: a name of its own each time)
    name = f"st_exports_{next(_numbers)}"
    r = admin.post("/api/dataset/", json={"name": name})
    assert r.status_code == 200, r.data
    ds = r.get_json()["id"]
    directory = DatasetModel.objects(id=ds).first().directory
    made = []
    for file_name, size, tags in (("coco-1.json", 4000, ["COCO"]), ("yolo-2.zip", 6000, ["YOLO", "detect"]),
                                  ("yolo-3.zip", 9000, ["YOLO", "segment"])):
        path = os.path.join(directory, ".exports", file_name)
        _write(path, size)
        export = ExportModel(dataset_id=ds, path=path, tags=tags)
        export.save()
        made.append(export)
    yield {"admin": admin, "ds": ds, "name": name, "directory": directory, "exports": made}
    ExportModel.objects.delete()
    TrainRunModel.objects.delete()
    EvalRunModel.objects.delete()
    admin.delete(f"/api/dataset/{ds}")


def test_export_list_only_for_admins(exports):
    plain = _login("st_plain")
    assert plain.get("/api/admin/storage/exports").status_code == 401
    assert plain.post("/api/admin/storage/exports/delete", json={"ids": [exports["exports"][0].id]}).status_code == 401
    assert os.path.isfile(exports["exports"][0].path)


def test_export_list_says_dataset_kind_size_age_and_use(exports):
    from database import EvalRunModel, TrainRunModel
    coco, detect, segment = exports["exports"]
    TrainRunModel(name="q", creator="x", export_id=detect.id, dataset_id=exports["ds"], status="queued").save()
    TrainRunModel(name="r", creator="x", export_id=detect.id, dataset_id=exports["ds"], status="running").save()
    TrainRunModel(name="d", creator="x", export_id=segment.id, dataset_id=exports["ds"], status="done").save()
    os.remove(coco.path)   # a record whose file is gone

    rows = {r["id"]: r for r in exports["admin"].get("/api/admin/storage/exports").get_json()["exports"]}
    assert len(rows) == 3
    assert rows[detect.id] == {
        "id": detect.id, "dataset_id": exports["ds"], "dataset": exports["name"], "kind": "YOLO-detect", "bytes": 6000,
        "created_at": rows[detect.id]["created_at"], "queued": 1, "running": 1, "trainings": 2}
    assert rows[detect.id]["created_at"].endswith("Z")
    # a finished training does not hold the export
    assert (rows[segment.id]["queued"], rows[segment.id]["running"], rows[segment.id]["trainings"]) == (0, 0, 1)
    assert rows[segment.id]["kind"] == "YOLO-segment" and rows[segment.id]["bytes"] == 9000
    assert rows[coco.id]["kind"] == "COCO" and rows[coco.id]["bytes"] is None

    # an evaluation waiting for it counts too
    EvalRunModel(run_id=1, export_id=segment.id, status="queued").save()
    rows = {r["id"]: r for r in exports["admin"].get("/api/admin/storage/exports").get_json()["exports"]}
    assert rows[segment.id]["queued"] == 1


def test_delete_chosen_exports_at_once(exports):
    from database import ExportModel
    from webserver.util import storage
    coco, detect, segment = exports["exports"]
    admin = exports["admin"]
    before = admin.get("/api/admin/storage?refresh=1").get_json()["usage"]["exports"]["bytes"]

    r = admin.post("/api/admin/storage/exports/delete", json={"ids": [coco.id, segment.id, segment.id]})
    assert r.status_code == 200, r.data
    assert r.get_json() == {"deleted": [coco.id, segment.id], "skipped": [], "bytes": 13000}
    assert not os.path.exists(coco.path) and not os.path.exists(segment.path)
    assert os.path.isfile(detect.path)                         # not chosen: untouched
    assert [e.id for e in ExportModel.objects] == [detect.id]
    # the sizes shown are measured again, without asking
    assert admin.get("/api/admin/storage").get_json()["usage"]["exports"]["bytes"] == before - 13000
    assert storage.export_files()[0]["id"] == detect.id


def test_an_export_a_training_waits_for_or_uses_is_not_deleted(exports):
    from database import ExportModel, TrainRunModel
    coco, detect, segment = exports["exports"]
    TrainRunModel(name="q", creator="x", export_id=detect.id, dataset_id=exports["ds"], status="queued").save()
    TrainRunModel(name="r", creator="x", export_id=segment.id, dataset_id=exports["ds"], status="running").save()
    r = exports["admin"].post("/api/admin/storage/exports/delete", json={"ids": [detect.id, segment.id, coco.id, 987654]})
    body = r.get_json()
    assert body["deleted"] == [coco.id] and body["bytes"] == 4000
    assert body["skipped"] == [{"id": detect.id, "reason": "in_use"}, {"id": segment.id, "reason": "in_use"},
                               {"id": 987654, "reason": "missing"}]
    assert os.path.isfile(detect.path) and os.path.isfile(segment.path)
    assert ExportModel.objects.count() == 2


def test_deleting_exports_removes_no_file_outside_the_export_folders(exports, tmp_path):
    from database import ExportModel
    elsewhere = tmp_path / "precious.zip"
    elsewhere.write_bytes(b"x" * 10)
    image = os.path.join(exports["directory"], "image.jpg")
    _write(image, 50)
    strays = []
    for path in (str(elsewhere), image):
        export = ExportModel(dataset_id=exports["ds"], path=path, tags=["COCO"])
        export.save()
        strays.append(export.id)
    body = exports["admin"].post("/api/admin/storage/exports/delete", json={"ids": strays}).get_json()
    assert body["deleted"] == strays and body["bytes"] == 0     # the records go, the files stay
    assert elsewhere.exists() and os.path.isfile(image)


@pytest.mark.parametrize("body", [{}, {"ids": []}, {"ids": "all"}, {"ids": ["1"]}, {"ids": [True]}, {"ids": [1.5]}])
def test_delete_needs_a_list_of_ids(exports, body):
    from database import ExportModel
    assert exports["admin"].post("/api/admin/storage/exports/delete", json=body).status_code == 400
    assert ExportModel.objects.count() == 3


# ---- the last backup ----

def _backup(folder, name, days_old, size=1000):
    import time
    path = os.path.join(folder, name)
    _write(path, size)
    at = time.time() - days_old * 86400
    os.utime(path, (at, at))
    return at


@pytest.fixture
def backups(folders):
    """The backups folder, empty."""
    for name in os.listdir(folders["backups"]):
        os.remove(os.path.join(folders["backups"], name))
    return folders["backups"]


def test_the_last_backup_is_shown_and_late_after_two_days(backups):
    import datetime
    admin = _login("st_admin", is_admin=True)

    def state():
        level = admin.get("/api/admin/storage/level").get_json()["backup"]
        assert admin.get("/api/admin/storage").get_json()["backup"]["state"] == level["state"]
        return level
    _backup(backups, "coco-2026-01-01_0300.archive.gz", 3)
    at = _backup(backups, "coco-2026-01-02_0300.archive.gz", 2.1, size=31650341)
    now = state()
    assert now["state"] == "late" and now["bytes"] == 31650341 and now["days"] == 2 and now["warn_days"] == 2
    assert now["name"] == "coco-2026-01-02_0300.archive.gz"
    shown = datetime.datetime.fromisoformat(now["at"].replace("Z", "+00:00")).timestamp()
    assert abs(shown - at) < 1.5
    _backup(backups, "coco-2026-01-03_0300.archive.gz", 1.9)
    assert state()["state"] == "ok"


def test_only_backups_that_worked_count(backups):
    admin = _login("st_admin", is_admin=True)
    _backup(backups, "coco-2026-01-01_0300.archive.gz", 5)
    _backup(backups, "coco-2026-01-05_0300.archive.gz.part", 0)    # cut off, or still being made
    _backup(backups, "coco-manual-2026-01-05.archive.gz", 0, size=0)  # the command failed: an empty file
    _backup(backups, "notes.txt", 0)
    now = admin.get("/api/admin/storage/level").get_json()["backup"]
    assert now["state"] == "late" and now["days"] == 5


def test_no_backup_at_all_and_no_folder(backups, monkeypatch):
    from config import Config
    admin = _login("st_admin", is_admin=True)
    get = lambda: admin.get("/api/admin/storage/level").get_json()["backup"]
    assert get()["state"] == "none" and get()["at"] is None
    # not visible from here (not mounted): that is not known, so no alarm
    monkeypatch.setattr(Config, "BACKUP_DIRECTORY", os.path.join(backups, "nowhere"))
    assert get()["state"] == "unknown"
    # 0: never warn (backups are made another way)
    monkeypatch.setattr(Config, "BACKUP_DIRECTORY", backups)
    monkeypatch.setattr(Config, "BACKUP_WARN_DAYS", 0)
    assert get()["state"] == "ok"
