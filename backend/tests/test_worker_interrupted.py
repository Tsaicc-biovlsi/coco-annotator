"""Exports, imports and scans run in the Celery worker: those a restart of
the worker cut off are marked when it starts again, those still in the queue
are left to it."""
import pytest

GROUPS = ("Annotation Export", "Annotation Import", "Directory Image Scan")


def _task(group, **kw):
    from database import TaskModel
    return TaskModel(group=group, name=f"worker-{group}", **kw).save()


@pytest.fixture
def tasks():
    from database import TaskModel
    TaskModel.objects.delete()
    yield {g: _task(g, status="PROGRESS", progress=40) for g in GROUPS}
    TaskModel.objects.delete()


def _start_worker():
    """What Celery does before a worker takes its first task."""
    import workers
    from celery.signals import worker_init
    return worker_init.send(sender="celery@test", instance=None, conf=workers.celery.conf, options={})


def test_a_worker_that_starts_marks_what_was_cut_off(tasks):
    _start_worker()
    for group, task in tasks.items():
        task.reload()
        assert task.status == "INTERRUPTED" and not task.completed and task.end_date is not None, group
        assert task.progress == 40
        assert len(task.logs) == 1 and "[WARNING]" in task.logs[0] and "worker restarted" in task.logs[0]
    # an export leaves nothing, the others keep what they had done
    assert "made no file" in tasks["Annotation Export"].logs[0]
    assert "kept" in tasks["Annotation Import"].logs[0] and "kept" in tasks["Directory Image Scan"].logs[0]
    _start_worker()                      # once is enough
    assert [len(t.reload().logs) for t in tasks.values()] == [1, 1, 1]


def test_the_rest_is_left_alone(tasks):
    waiting = [_task(g) for g in GROUPS]                                # PENDING: still in the queue
    ended = _task(GROUPS[0], status="PROGRESS", progress=100, completed=True)
    failed = _task(GROUPS[0], status="FAILURE", failed=True, completed=True, progress=100)
    website = [_task(g, status="PROGRESS") for g in ("Model Pre-annotation", "Video Import", "test")]
    others = [*waiting, ended, failed, *website]
    before = [t.status for t in others]
    _start_worker()
    assert [t.reload().status for t in others] == before
    assert not any(t.logs for t in others)


def test_the_website_does_not_do_it(tasks):
    """It starts while the worker may be in the middle of them."""
    from webserver.util import interrupted
    interrupted.mark_interrupted()
    assert {t.reload().status for t in tasks.values()} == {"PROGRESS"}


def test_the_database_starts_a_little_later(tasks, monkeypatch):
    from pymongo.errors import ServerSelectionTimeoutError
    from database import TaskModel
    from workers import interrupted
    monkeypatch.setattr(interrupted, "RETRY_PAUSE", 0)
    real, tries = TaskModel.mark_interrupted, []

    def not_yet(*args, **kwargs):
        tries.append(1)
        if len(tries) < 3:
            raise ServerSelectionTimeoutError("no servers found yet")
        return real(*args, **kwargs)
    monkeypatch.setattr(TaskModel, "mark_interrupted", not_yet)
    _start_worker()
    assert len(tries) == 3 and tasks[GROUPS[0]].reload().status == "INTERRUPTED"
