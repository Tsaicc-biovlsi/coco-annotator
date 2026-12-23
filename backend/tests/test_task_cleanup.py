"""Records of long-finished tasks are dropped with the trash cleanup; the
Tasks page gets the unfinished tasks and only the newest finished ones."""
import datetime

import pytest

from webserver.util import interrupted, task_cleanup, trash

pytestmark = pytest.mark.order(-1)

NOW = datetime.datetime(2026, 12, 23, 12, 0, 0)


def _ago(days):
    return NOW - datetime.timedelta(days=days)


@pytest.fixture
def tasks(monkeypatch):
    from config import Config
    from database import TaskModel
    monkeypatch.setattr(Config, "TASK_DAYS", 90)
    made = []

    def add(group="Export COCO", **fields):
        task = TaskModel(group=group, name=f"cleanup {len(made)}", creator="smoke", **fields)
        task.save()
        made.append(task.id)
        return task.id
    yield add
    TaskModel.objects(id__in=made).delete()


def _left(ids):
    from database import TaskModel
    return {t.id for t in TaskModel.objects(id__in=list(ids))}


def test_only_long_finished_tasks_go(tasks):
    old_done = tasks(completed=True, progress=100, start_date=_ago(120), end_date=_ago(100))
    old_failed = tasks(completed=True, failed=True, status="FAILURE", progress=100,
                       start_date=_ago(120), end_date=_ago(91))
    no_end = tasks(completed=True, progress=100, start_date=_ago(200))  # from before end dates
    recent = tasks(completed=True, progress=100, start_date=_ago(100), end_date=_ago(89))
    running = tasks(status="PROGRESS", progress=40, start_date=_ago(400))
    waiting = tasks(status="PENDING", start_date=_ago(400))
    resumable = tasks(group=interrupted.PREANNOTATION_GROUP, status=interrupted.INTERRUPTED,
                      start_date=_ago(300), end_date=_ago(300), metadata={"run": {"model": "a.pt"}})
    dead = tasks(group=interrupted.VIDEO_GROUP, status=interrupted.INTERRUPTED,
                 start_date=_ago(300), end_date=_ago(300))
    dead_recent = tasks(group=interrupted.VIDEO_GROUP, status=interrupted.INTERRUPTED,
                        start_date=_ago(3), end_date=_ago(3))
    everything = [old_done, old_failed, no_end, recent, running, waiting, resumable, dead, dead_recent]

    assert set(task_cleanup.expired(NOW)) & set(everything) == {old_done, old_failed, no_end, dead}
    task_cleanup.expire(NOW)
    assert _left(everything) == {recent, running, waiting, resumable, dead_recent}


def test_zero_days_keeps_everything(tasks, monkeypatch):
    from config import Config
    old = tasks(completed=True, progress=100, start_date=_ago(4000), end_date=_ago(4000))
    monkeypatch.setattr(Config, "TASK_DAYS", 0)
    assert task_cleanup.expired(NOW) == [] and task_cleanup.expire(NOW) == 0
    assert _left([old]) == {old}


def test_days_from_the_environment(tasks, monkeypatch):
    from config import Config
    a = tasks(completed=True, progress=100, start_date=_ago(12), end_date=_ago(11))
    b = tasks(completed=True, progress=100, start_date=_ago(9), end_date=_ago(9))
    monkeypatch.setattr(Config, "TASK_DAYS", 10)
    task_cleanup.expire(NOW)
    assert _left([a, b]) == {b}


def test_default_is_ninety_days():
    import os
    if "TASK_DAYS" in os.environ:
        pytest.skip("set for this run")
    from config import Config
    assert Config.TASK_DAYS == 90


def test_runs_with_the_trash_cleanup_even_when_the_trash_is_kept_for_ever(tasks, monkeypatch):
    from config import Config
    real_now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    old = tasks(completed=True, progress=100, start_date=real_now - datetime.timedelta(days=200),
                end_date=real_now - datetime.timedelta(days=200))
    new = tasks(completed=True, progress=100, start_date=real_now, end_date=real_now)
    monkeypatch.setattr(Config, "TRASH_DAYS", 0)
    trash.purge_expired(force=True)
    assert _left([old, new]) == {new}
    # at most once an hour: the next call does nothing
    again = tasks(completed=True, progress=100, start_date=real_now - datetime.timedelta(days=200),
                  end_date=real_now - datetime.timedelta(days=200))
    trash.purge_expired()
    assert _left([again]) == {again}


def test_what_refers_to_the_task_by_number_still_works(world, tasks):
    """The activity log takes an import back by the task's number, which the
    annotations carry themselves: the task's record is not needed."""
    from database import ActivityModel, AnnotationModel, ImageModel, TaskModel
    from webserver.util import activity
    ds = world["dataset"]["id"]
    image = ImageModel.objects(dataset_id=ds, deleted=False).first()
    task_id = tasks(group="Import COCO", completed=True, progress=100, dataset_id=ds,
                    start_date=_ago(120), end_date=_ago(120))
    ann = AnnotationModel(image_id=image.id, dataset_id=ds, category_id=world["dataset"]["categories"][0],
                          segmentation=[[1, 1, 30, 1, 30, 30, 1, 30]], bbox=[1, 1, 29, 29], area=841)
    ann.import_task = task_id
    ann.save()
    entry = ActivityModel(action="import", user="smoke", dataset_id=ds, task_id=task_id)
    entry.save()
    try:
        task_cleanup.expire(NOW)
        assert TaskModel.objects(id=task_id).first() is None

        class Admin:
            username = "smoke"
            name = "Smoke"
            is_admin = True
        assert activity.undo_import(Admin(), entry) == 1
        assert AnnotationModel.objects(id=ann.id).first().deleted is True
        # a new task never gets the number of a dropped one
        assert tasks(completed=True) > task_id
    finally:
        AnnotationModel.objects(id=ann.id).delete()
        entry.delete()


# ---------------------------------------------------------------- the page

def test_list_is_unfinished_plus_the_newest_finished(world, tasks):
    c = world["client"]
    done = [tasks(completed=True, progress=100, start_date=NOW, end_date=NOW) for _ in range(6)]
    running = tasks(status="PROGRESS", progress=10, start_date=_ago(1))
    mine = set(done) | {running}

    got = [t["id"] for t in c.get("/api/tasks/?limit=3").get_json() if t["id"] in mine]
    assert got == [running] + sorted(done, reverse=True)[:3]

    older = c.get(f"/api/tasks/?limit=2&before={min(got[1:])}").get_json()
    assert [t["id"] for t in older if t["id"] in mine] == sorted(done, reverse=True)[3:5]
    assert all(t["completed"] for t in older)

    rows = c.get("/api/tasks/").get_json()
    row = next(t for t in rows if t["id"] == running)
    assert "metadata" not in row and "logs" not in row and row["resumable"] is False
    assert {t["id"] for t in rows} >= mine  # the default takes the newest 200


def test_one_task_alone(world, tasks):
    c = world["client"]
    task_id = tasks(completed=True, progress=100, dataset_id=world["dataset"]["id"], start_date=NOW, end_date=NOW)
    row = c.get(f"/api/tasks/{task_id}").get_json()
    assert row["id"] == task_id and row["completed"] is True and row["dataset_name"] == "smoke"
    assert c.get("/api/tasks/987654321").status_code == 404


def test_summary_counts_without_loading(world, tasks):
    from database import TaskModel
    c = world["client"]
    before = c.get("/api/tasks/summary").get_json()
    tasks(completed=True, progress=100)
    tasks(completed=True, progress=100, errors=2)
    tasks(status="PROGRESS", progress=10)
    tasks(group=interrupted.VIDEO_GROUP, status=interrupted.INTERRUPTED)
    after = c.get("/api/tasks/summary").get_json()
    assert after["total"] - before["total"] == 4
    assert after["done"] - before["done"] == 2
    assert after["running"] - before["running"] == 1
    assert after["interrupted"] - before["interrupted"] == 1
    assert after["problems"] - before["problems"] == 2
    assert after["total"] == TaskModel.objects.count()
    assert interrupted.VIDEO_GROUP in after["groups"] and after["keep_days"] == 90


def test_indexes_for_the_page():
    from database import TaskModel, ensure_indexes
    ensure_indexes()
    info = TaskModel._get_collection().index_information()
    keys = {tuple(k for k, _ in spec["key"]) for spec in info.values()}
    assert ("completed", "_id") in keys and ("end_date",) in keys
