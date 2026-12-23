"""Tasks that ran inside the web server (whole-dataset pre-annotation, video
import) and were cut off by its restart: marked at start-up, shown as
interrupted, and a pre-annotation can go on from where it stopped."""
import os

import pytest

from webserver.util import interrupted, preannotate
from webserver.util.passwords import hash_password

pytestmark = pytest.mark.order(-1)


def _login(username, **fields):
    from database import LoginAttemptModel, UserModel
    from webserver import app
    LoginAttemptModel.objects.delete()
    UserModel.objects(username=username).delete()
    UserModel(username=username, password=hash_password("pw"), name=username, **fields).save()
    c = app.test_client()
    assert c.post("/api/user/login", json={"username": username, "password": "pw"}).status_code == 200
    return c


def _task(group, **fields):
    from database import TaskModel
    task = TaskModel(group=group, name=f"it {group}", **fields)
    task.save()
    return task


def _models_api():
    # (webserver.api is the blueprint, not the package: get the module itself)
    import importlib
    return importlib.import_module("webserver.api.models")


class Restart(BaseException):
    """Stands in for the server going away in the middle of a run (not an
    Exception: the run must not catch it as a failed image and carry on)."""


@pytest.fixture
def run(dataset_directory, monkeypatch):
    """A dataset of six images, an admin, and a model that finds one "thing"
    per image and can be told to die at a given image."""
    from PIL import Image
    from database import AnnotationModel, DatasetModel, ImageModel, TaskModel, UserModel
    name = "it_resume"
    admin = _login("it_admin", is_admin=True)
    old = DatasetModel.objects(name=name).first()
    if old is not None:
        AnnotationModel.objects(dataset_id=old.id).delete()
        ImageModel.objects(dataset_id=old.id).delete()
        TaskModel.objects(dataset_id=old.id).delete()
        old.delete()
    r = admin.post("/api/dataset/", json={"name": name, "categories": ["it_thing"]})
    assert r.status_code == 200, r.data
    ds = r.get_json()["id"]
    folder = os.path.join(dataset_directory, name)
    os.makedirs(folder, exist_ok=True)
    for i in range(6):
        Image.new("RGB", (64, 48), (30 * i, 80, 120)).save(os.path.join(folder, f"f{i}.jpg"))
    assert admin.get(f"/api/dataset/{ds}/scan").status_code == 200

    state = {"calls": [], "die_at": None, "empty": set()}

    def fake_predict(model_name, path, conf=0.25):
        file_name = os.path.basename(path)
        if state["die_at"] == file_name:
            raise Restart(file_name)
        state["calls"].append(file_name)
        if file_name in state["empty"]:
            return []
        return [{"class_name": "it_thing", "score": 0.9, "bbox": [1, 1, 20, 20], "area": 400,
                 "segmentation": [[1, 1, 21, 1, 21, 21, 1, 21]], "isbbox": True}]

    monkeypatch.setattr(preannotate.yolo, "predict", fake_predict)
    monkeypatch.setattr(type(preannotate.yolo), "installed", property(lambda self: True))
    # the model file is there and turned on (the API checks before continuing)
    monkeypatch.setattr(_models_api(), "_check_model", lambda name: None)
    return {"admin": admin, "dataset": DatasetModel.objects(id=ds).first(), "state": state,
            "user": UserModel.objects(username="it_admin").first()}


def _interrupt_at(run, file_name, monkeypatch, **options):
    """Start a whole-dataset run and cut it off when it reaches ``file_name``."""
    from database import TaskModel
    run["state"]["die_at"] = file_name
    # the process is gone: nothing of the run's own clean-up happens either
    monkeypatch.setattr(TaskModel, "set_progress", _progress_until_restart(TaskModel.set_progress))
    with pytest.raises(Restart):
        preannotate.annotate_dataset(run["dataset"], "it-model.pt", user=run["user"], background=False, **options)
    monkeypatch.undo_set_progress()
    run["state"]["die_at"] = None
    task = TaskModel.objects(dataset_id=run["dataset"].id).order_by("-id").first()
    assert task.status == "PROGRESS" and not task.completed      # stuck, as after a real restart
    return task


def _progress_until_restart(real):
    def set_progress(self, percent, socket=None):
        if percent >= 100:
            raise Restart("the clean-up never ran")
        return real(self, percent, socket=socket)
    return set_progress


@pytest.fixture(autouse=True)
def _undo_helper(monkeypatch):
    """monkeypatch.undo_set_progress(): put TaskModel.set_progress back mid-test."""
    from database import TaskModel
    real = TaskModel.set_progress
    monkeypatch.undo_set_progress = lambda: monkeypatch.setattr(TaskModel, "set_progress", real)


# ---------------------------------------------------------------- start-up

def test_startup_marks_only_tasks_that_ran_in_the_web_server():
    from database import TaskModel
    pre = _task(interrupted.PREANNOTATION_GROUP, status="PROGRESS", progress=40)
    video = _task(interrupted.VIDEO_GROUP, status="PROGRESS", progress=10)
    waiting = _task(interrupted.VIDEO_GROUP)                                   # thread never got going
    finished = _task(interrupted.PREANNOTATION_GROUP, status="PROGRESS", progress=100, completed=True)
    celery = [_task(group, status="PROGRESS", progress=50)
              for group in ("Annotation Export", "Annotation Import", "Directory Image Scan", "test")]

    marked = interrupted.mark_interrupted()
    assert set(marked) >= {pre.id, video.id, waiting.id}
    assert finished.id not in marked and not set(marked) & {t.id for t in celery}

    for task in (pre, video, waiting):
        task.reload()
        assert task.status == "INTERRUPTED" and not task.completed and task.end_date is not None
        assert len(task.logs) == 1 and "website restarted" in task.logs[0] and "[WARNING]" in task.logs[0]
    assert pre.progress == 40                               # how far it got is kept
    finished.reload()
    assert finished.status == "PROGRESS" and finished.completed and finished.logs == []
    for task in celery:                                     # the worker may still be at it
        task.reload()
        assert task.status == "PROGRESS" and task.logs == [] and task.end_date is None

    # starting again changes nothing more
    assert not set(interrupted.mark_interrupted()) & {pre.id, video.id, waiting.id}
    pre.reload()
    assert len(pre.logs) == 1


def test_the_app_does_it_when_it_starts(monkeypatch):
    import webserver
    calls = []
    monkeypatch.setattr(interrupted, "mark_interrupted", lambda: calls.append(1))
    monkeypatch.setattr(webserver.thumbnails, "generate_thumbnails", lambda: None)
    webserver.create_app()
    assert calls == [1]


# ---------------------------------------------------------------- tasks page

def test_tasks_api_shows_the_state_and_lets_it_be_deleted(run):
    admin = run["admin"]
    stuck = _task(interrupted.VIDEO_GROUP, status="PROGRESS", progress=30, creator="it_admin")
    running = _task("Annotation Export", status="PROGRESS", progress=30, creator="it_admin")
    interrupted.mark_interrupted()

    rows = {t["id"]: t for t in admin.get("/api/tasks/").get_json()}
    assert rows[stuck.id]["status"] == "INTERRUPTED" and rows[stuck.id]["completed"] is False
    assert rows[stuck.id]["resumable"] is False             # a video import is started again by hand
    assert rows[running.id]["status"] == "PROGRESS"
    assert "metadata" not in rows[stuck.id]
    assert any("website restarted" in line for line in admin.get(f"/api/tasks/{stuck.id}/logs").get_json()["logs"])

    assert admin.post(f"/api/tasks/{stuck.id}/resume").status_code == 400
    assert admin.delete(f"/api/tasks/{running.id}").status_code == 400      # still running: stays
    assert admin.delete(f"/api/tasks/{stuck.id}").status_code == 200
    running.delete()


# ---------------------------------------------------------------- going on

def test_resume_goes_on_where_it_stopped(run, monkeypatch):
    from database import ActivityModel, AnnotationModel, TaskModel
    admin, state = run["admin"], run["state"]
    state["empty"] = {"f1.jpg"}                             # nothing found there: still done
    task = _interrupt_at(run, "f3.jpg", monkeypatch, skip_annotated=False)
    assert state["calls"] == ["f0.jpg", "f1.jpg", "f2.jpg"]
    assert AnnotationModel.objects(import_task=task.id).count() == 2

    assert task.id in interrupted.mark_interrupted()
    row = next(t for t in admin.get("/api/tasks/").get_json() if t["id"] == task.id)
    assert row["status"] == "INTERRUPTED" and row["resumable"] is True
    logs = admin.get(f"/api/tasks/{task.id}/logs").get_json()["logs"]
    assert any("website restarted" in line and "can be continued" in line for line in logs)

    state["calls"].clear()
    monkeypatch.setattr(preannotate.threading, "Thread", _Inline)
    # the model was removed or turned off meanwhile: said so, and it can be tried again later
    with monkeypatch.context() as m:
        m.setattr(_models_api(), "_check_model", lambda name: ({"message": "Unknown model"}, 400))
        r = admin.post(f"/api/tasks/{task.id}/resume")
        assert r.status_code == 400 and r.get_json()["message"] == "Unknown model"
        assert TaskModel.objects(id=task.id).first().status == "INTERRUPTED" and state["calls"] == []
    r = admin.post(f"/api/tasks/{task.id}/resume")
    assert r.status_code == 200, r.data
    # only the images not done before: not f0-f2 again (f1 had no predictions)
    assert state["calls"] == ["f3.jpg", "f4.jpg", "f5.jpg"]

    task = TaskModel.objects(id=task.id).first()
    assert task.completed and task.progress == 100 and task.status == "PROGRESS" and task.errors == 0
    # one annotation per image with predictions, none twice; all of the same task
    made = [a.image_id for a in AnnotationModel.objects(import_task=task.id, deleted=False)]
    assert len(made) == 5 and len(set(made)) == 5
    assert any("3 images were done before" in line for line in task.logs)
    counts = ActivityModel.objects(task_id=task.id, action="auto_annotate").first().counts
    assert counts == {"annotations": 5, "images": 6}

    # finished: nothing left to continue
    assert admin.post(f"/api/tasks/{task.id}/resume").status_code == 400


class _Inline:
    """threading.Thread that runs at once (the API starts runs in the background)."""
    def __init__(self, target, args=(), daemon=None):
        self.target, self.args = target, args

    def start(self):
        self.target(*self.args)


def test_resume_keeps_the_settings_of_the_run(run, monkeypatch):
    from database import AnnotationModel, CategoryModel, ImageModel, TaskModel
    state = run["state"]
    dataset = run["dataset"]
    other = CategoryModel(name="it_mapped")
    other.save()
    dataset.update(add_to_set__categories=other.id)
    dataset.reload()
    seen = []
    real = preannotate.yolo.predict

    def predict(model_name, path, conf=0.25):
        seen.append((model_name, conf))
        return real(model_name, path, conf=conf)
    monkeypatch.setattr(preannotate.yolo, "predict", predict)

    # one image already has a person's annotation: "skip annotated" leaves it out, before and after
    first = ImageModel.objects(dataset_id=dataset.id, file_name="f0.jpg").first()
    first.update(annotated=True, num_annotations=1)
    task = _interrupt_at(run, "f2.jpg", monkeypatch, skip_annotated=True, conf=0.6,
                         class_map={"it_thing": other.id})
    assert state["calls"] == ["f1.jpg"]
    interrupted.mark_interrupted()

    state["calls"].clear()
    assert preannotate.resume_dataset(TaskModel.objects(id=task.id).first(), user=run["user"], background=False)
    assert state["calls"] == ["f2.jpg", "f3.jpg", "f4.jpg", "f5.jpg"]
    assert set(seen) == {("it-model.pt", 0.6)}
    made = AnnotationModel.objects(import_task=task.id)
    assert made.count() == 5 and set(made.distinct("category_id")) == {other.id}
    # a second press does nothing
    assert preannotate.resume_dataset(TaskModel.objects(id=task.id).first(), user=run["user"], background=False) is False
    other.delete()


def test_an_image_cut_off_after_its_annotations_were_saved_is_not_done_twice(run, monkeypatch):
    """The restart can fall between saving an image's annotations and noting
    that the image is done."""
    from database import AnnotationModel, ImageModel, TaskModel
    task = _interrupt_at(run, "f2.jpg", monkeypatch, skip_annotated=False)
    # as if f2 had been annotated too, but not yet noted
    f2 = ImageModel.objects(dataset_id=run["dataset"].id, file_name="f2.jpg").first()
    extra = AnnotationModel(image_id=f2.id, category_id=run["dataset"].categories[0], import_task=task.id,
                            segmentation=[[1, 1, 9, 1, 9, 9]], bbox=[1, 1, 8, 8], area=64)
    extra.save()
    interrupted.mark_interrupted()
    run["state"]["calls"].clear()
    assert preannotate.resume_dataset(TaskModel.objects(id=task.id).first(), user=run["user"], background=False)
    assert run["state"]["calls"] == ["f3.jpg", "f4.jpg", "f5.jpg"]
    assert AnnotationModel.objects(image_id=f2.id, import_task=task.id).count() == 1


def test_who_may_continue(run, monkeypatch):
    from database import TaskModel
    task = _interrupt_at(run, "f1.jpg", monkeypatch, skip_annotated=False)
    interrupted.mark_interrupted()
    stranger = _login("it_stranger")
    assert stranger.post(f"/api/tasks/{task.id}/resume").status_code in (400, 403)
    # a run from before its settings were kept with the task
    TaskModel.objects(id=task.id).update(set__metadata={})
    r = run["admin"].post(f"/api/tasks/{task.id}/resume")
    assert r.status_code == 400 and r.get_json()["code"] == "not_resumable"
    assert TaskModel.objects(id=task.id).first().status == "INTERRUPTED"
