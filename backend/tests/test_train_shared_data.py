"""Training data shared between runs (trainer/shared_data.py) and merging
the copies from before (trainer/shared_migrate.py)."""
import os
import shutil
import zipfile

import pytest


def _zip(path, extra=None):
    files = {"data.yaml": "train: d/train/images\nval: d/val/images\nnames:\n  0: 'x'\n",
             "d/train/images/a.jpg": "A" * 2000, "d/train/labels/a.txt": "0 0.5 0.5 0.1 0.1\n",
             "d/val/images/b.jpg": "B" * 1500, "d/val/labels/b.txt": "0 0.4 0.4 0.1 0.1\n"}
    files.update(extra or {})
    with zipfile.ZipFile(path, "w") as zf:
        for name, text in files.items():
            zf.writestr(name, text)
    return str(path)


@pytest.fixture
def models(tmp_path, monkeypatch):
    from database import ExportModel, TrainRunModel
    monkeypatch.setenv("MODELS_DIRECTORY", str(tmp_path / "models"))
    TrainRunModel.objects.delete()
    ExportModel.objects.delete()
    yield tmp_path
    TrainRunModel.objects.delete()
    ExportModel.objects.delete()


def _export(tmp_path, name="e.zip", **kw):
    from database import ExportModel
    export = ExportModel(dataset_id=1, path=_zip(tmp_path / name, **kw))
    export.save()
    return export


def _run(export_id, status="done", creator="x", **kw):
    from database import TrainRunModel
    run = TrainRunModel(name="r", creator=creator, export_id=export_id, dataset_id=1, task="detect", status=status, **kw)
    run.save()
    return run


def _prepare(run, resume=False):
    from trainer import runner
    work = runner.work_dir(run.id)
    os.makedirs(work, exist_ok=True)
    return runner.LocalIO(run).prepare(work, resume), work


def _shared():
    from trainer import shared_data
    root = shared_data.shared_root()
    return sorted(os.listdir(root)) if os.path.isdir(root) else []


def test_an_export_is_unpacked_once_for_all_its_runs(models):
    from trainer import shared_data
    export = _export(models)
    runs = [_run(export.id) for _ in range(3)]
    paths = [_prepare(r) for r in runs]

    assert len(_shared()) == 1
    shared = os.path.join(shared_data.shared_root(), _shared()[0])
    assert shared_data.is_complete(shared)
    assert shared_data.read_meta(shared)["export_id"] == export.id
    for data, work in paths:
        link = os.path.join(work, "data")
        assert os.path.islink(link) and not os.path.isabs(os.readlink(link))
        assert os.path.realpath(link) == os.path.realpath(shared)
        # what Ultralytics is given goes through the run's own folder
        assert data == os.path.join(link, "data.yaml") and os.path.isfile(data)
        assert open(os.path.join(link, "d/train/images/a.jpg")).read() == "A" * 2000
    assert len(shared_data.users(shared)) == 3
    # one copy on disk, whatever the number of runs
    assert sum(len(files) for _, _, files in os.walk(shared_data.training_root())) == 5 + 2


def test_another_export_gets_its_own_copy(models):
    a = _export(models, "a.zip")
    b = _export(models, "b.zip", extra={"d/train/images/c.jpg": "C"})
    _prepare(_run(a.id))
    _prepare(_run(b.id))
    assert len(_shared()) == 2


def test_shared_data_stays_until_its_last_run_is_removed(models):
    from trainer import shared_data
    export = _export(models)
    first, second = _run(export.id), _run(export.id)
    _prepare(first)
    _prepare(second)
    shared = os.path.join(shared_data.shared_root(), _shared()[0])

    shared_data.remove_run(first.id)
    first.delete()
    assert os.path.isdir(shared) and shared_data.is_complete(shared)
    assert os.path.isfile(os.path.join(shared_data._runner().work_dir(second.id), "data", "data.yaml"))

    shared_data.remove_run(second.id)
    second.delete()
    assert _shared() == []


@pytest.mark.parametrize("status", ["queued", "running"])
def test_shared_data_stays_for_a_run_that_waits_or_trains_on_the_export(models, status):
    """A queued run has not linked yet, a running one may be about to."""
    from trainer import shared_data
    export = _export(models)
    done = _run(export.id)
    waiting = _run(export.id, status=status)
    _prepare(done)
    shared_data.remove_run(done.id)
    done.delete()
    assert len(_shared()) == 1

    # the waiting run itself being removed does not keep it
    shared = os.path.join(shared_data.shared_root(), _shared()[0])
    assert shared_data.release(shared, but_run=waiting.id) is True
    assert _shared() == []


def test_removing_a_run_through_the_api_releases_its_shared_data(models):
    from database import UserModel
    from webserver import app
    from webserver.util.passwords import hash_password
    UserModel.objects(username="sd_admin").delete()
    UserModel(username="sd_admin", password=hash_password("pw"), name="a", is_admin=True).save()
    client = app.test_client()
    assert client.post("/api/user/login", json={"username": "sd_admin", "password": "pw"}).status_code == 200
    export = _export(models)
    a, b = _run(export.id, creator="sd_admin"), _run(export.id, creator="sd_admin")
    _prepare(a)
    _prepare(b)
    assert client.delete(f"/api/train/{a.id}").status_code == 200
    assert len(_shared()) == 1
    assert client.delete(f"/api/train/{b.id}").status_code == 200
    assert _shared() == []


def test_release_touches_nothing_outside_the_shared_folder(models):
    from trainer import shared_data
    outside = models / "models" / ".training" / "run-99" / "data"
    outside.mkdir(parents=True)
    (outside / "x").write_text("x")
    assert shared_data.release(str(outside)) is False
    assert (outside / "x").exists()


def test_missing_shared_data_is_unpacked_again_from_the_export(models):
    from trainer import shared_data
    export = _export(models)
    run = _run(export.id, status="stopped")
    _, work = _prepare(run)
    shutil.rmtree(os.path.join(shared_data.shared_root(), _shared()[0]))
    assert not os.path.isdir(os.path.join(work, "data"))     # the link leads nowhere

    assert _prepare(run, resume=True)[0] is not None
    assert os.path.isfile(os.path.join(work, "data", "d/val/images/b.jpg"))
    # going on with data that is there: nothing to do
    assert _prepare(run, resume=True)[0] is None


def test_a_half_unpacked_copy_is_not_used(models):
    from trainer import shared_data
    export = _export(models)
    half = os.path.join(shared_data.shared_root(), shared_data.export_key(export))
    os.makedirs(half)
    open(os.path.join(half, "data.yaml"), "w").close()       # cut off before it was complete
    data, _ = _prepare(_run(export.id))
    assert os.path.getsize(data) > 0 and shared_data.is_complete(half)


def test_shared_data_and_export_both_gone_is_said_clearly(models):
    from trainer import shared_data
    export = _export(models)
    run = _run(export.id, status="stopped")
    _, work = _prepare(run)
    shutil.rmtree(os.path.join(shared_data.shared_root(), _shared()[0]))
    os.remove(export.path)
    with pytest.raises(ValueError) as error:
        _prepare(run, resume=True)
    text = str(error.value)
    assert "shared copy" in text and f"#{export.id}" in text and "deleted" in text
    # a new training on a deleted export
    with pytest.raises(ValueError, match="no longer exists"):
        _prepare(_run(export.id))


def test_a_run_from_before_keeps_working_with_its_own_copy(models):
    export = _export(models)
    run = _run(export.id, status="stopped")
    from trainer import runner
    own = os.path.join(runner.work_dir(run.id), "data")
    os.makedirs(own)
    open(os.path.join(own, "data.yaml"), "w").write("x")
    assert _prepare(run, resume=True)[0] is None
    assert os.path.isdir(own) and not os.path.islink(own)
    assert _shared() == []


# ---- merging the copies from before ----

def _own_copy(run, zip_path, change=None, cache=False):
    from trainer import runner
    own = os.path.join(runner.work_dir(run.id), "data")
    os.makedirs(own)
    with zipfile.ZipFile(zip_path) as zf:
        zf.extractall(own)
    if change:  # other content, the same size
        size = os.path.getsize(os.path.join(own, change))
        open(os.path.join(own, change), "w").write("Z" * size)
    if cache:
        open(os.path.join(own, "d/train/labels.cache"), "w").write("cache")
    return own


def test_survey_counts_without_changing_anything(models):
    from trainer import shared_migrate
    export = _export(models)
    runs = [_run(export.id) for _ in range(3)]
    copies = [_own_copy(r, export.path, cache=(i == 1)) for i, r in enumerate(runs)]
    report = shared_migrate.survey()
    assert len(report["groups"]) == 1
    group = report["groups"][0]
    assert group["runs"] == [r.id for r in runs] and group["export_exists"] is True
    one = 2000 + 1500 + sum(len(t) for t in ("0 0.5 0.5 0.1 0.1\n", "0 0.4 0.4 0.1 0.1\n")) + \
        len("train: d/train/images\nval: d/val/images\nnames:\n  0: 'x'\n")
    assert report["saving"] >= 2 * one
    assert all(os.path.isdir(c) and not os.path.islink(c) for c in copies)
    assert _shared() == []


def test_merge_without_apply_changes_nothing(models):
    from trainer import shared_migrate
    export = _export(models)
    copies = [_own_copy(_run(export.id), export.path) for _ in range(2)]
    lines = []
    assert shared_migrate.merge(apply=False, log=lines.append) > 0
    assert all(os.path.isdir(c) and not os.path.islink(c) for c in copies)
    assert _shared() == []


def test_merge_keeps_one_copy_of_identical_ones(models):
    from trainer import shared_data, shared_migrate
    export = _export(models)
    runs = [_run(export.id) for _ in range(3)]
    copies = [_own_copy(r, export.path, cache=(i == 2)) for i, r in enumerate(runs)]
    freed = shared_migrate.merge(apply=True, log=lambda line: None)
    assert freed > 0
    assert _shared() == [shared_data.export_key(export)]      # the same place a new training uses
    shared = os.path.join(shared_data.shared_root(), _shared()[0])
    for copy in copies:
        assert os.path.islink(copy) and os.path.realpath(copy) == os.path.realpath(shared)
        assert open(os.path.join(copy, "d/val/images/b.jpg")).read() == "B" * 1500
    # and a new training on that export uses it as it is
    data, work = _prepare(_run(export.id))
    assert len(_shared()) == 1 and os.path.isfile(data)
    # merging again finds nothing to do
    assert shared_migrate.merge(apply=True, log=lambda line: None) == 0


def test_merge_never_removes_a_copy_that_differs(models):
    """Same names and sizes, other content: both are kept."""
    from trainer import shared_migrate
    export = _export(models)
    same = _own_copy(_run(export.id), export.path)
    other = _own_copy(_run(export.id), export.path, change="d/train/images/a.jpg")
    assert len(shared_migrate.survey()["groups"]) == 1       # looks the same by names and sizes
    shared_migrate.merge(apply=True, log=lambda line: None)
    assert open(os.path.join(same, "d/train/images/a.jpg")).read() == "A" * 2000
    assert open(os.path.join(other, "d/train/images/a.jpg")).read() == "Z" * 2000
    assert len(_shared()) == 2


def test_merge_keeps_the_only_copy_of_a_deleted_export(models):
    from trainer import shared_migrate
    export = _export(models)
    runs = [_run(export.id) for _ in range(2)]
    copies = [_own_copy(r, export.path) for r in runs]
    os.remove(export.path)                                    # the export was deleted since
    assert shared_migrate.survey()["groups"][0]["export_exists"] is False
    shared_migrate.merge(apply=True, log=lambda line: None)
    assert len(_shared()) == 1 and "legacy" in _shared()[0]
    for copy in copies:                                       # one copy left, both runs still have their data
        assert open(os.path.join(copy, "d/train/images/a.jpg")).read() == "A" * 2000
    # and it goes only with the last run
    from trainer import shared_data
    shared_data.remove_run(runs[0].id)
    runs[0].delete()
    assert len(_shared()) == 1
    assert os.path.isfile(os.path.join(copies[1], "data.yaml"))


@pytest.mark.parametrize("status", ["queued", "running"])
def test_merge_leaves_runs_in_progress_and_unknown_folders_alone(models, status):
    from trainer import runner, shared_migrate
    export = _export(models)
    done = [_own_copy(_run(export.id), export.path) for _ in range(2)]
    busy = _own_copy(_run(export.id, status=status), export.path)
    unknown = os.path.join(runner.work_dir(9999), "data")     # no run record
    os.makedirs(unknown)
    shutil.copy(os.path.join(busy, "data.yaml"), unknown)
    lines = []
    shared_migrate.merge(apply=True, log=lines.append)
    assert all(os.path.islink(c) for c in done)
    assert os.path.isdir(busy) and not os.path.islink(busy)
    assert os.path.isdir(unknown) and not os.path.islink(unknown)
    assert any("left as it is" in line for line in lines)
