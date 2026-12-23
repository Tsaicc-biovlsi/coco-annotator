"""A training or an evaluation never leaves its program running, or its files
behind, when its record is removed, the database is away for a moment or
something fails; and the trainer is not taken for switched off while it
unpacks or packs."""
import datetime
import os
import signal
import sys
import threading
import time
import zipfile

import pytest

# a training that never ends by itself, with a helper process (as the data
# loaders are); both numbers are written down
CHILD = r'''
import os, subprocess, sys, time
helper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
with open(sys.argv[1] + ".tmp", "w") as fp:
    fp.write(f"{os.getpid()} {helper.pid}")
os.rename(sys.argv[1] + ".tmp", sys.argv[1])
print("training", flush=True)
time.sleep(float(sys.argv[2]))
'''


def _running(pid):
    try:
        with open(f"/proc/{pid}/stat") as fp:
            return fp.read().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return False


def _wait(what, seconds=10):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if what():
            return True
        time.sleep(0.02)
    return False


class Child:
    """The stand-in for Ultralytics and what became of it."""

    def __init__(self, folder):
        self.script = folder / "child.py"
        self.script.write_text(CHILD)
        self.file = folder / "pids"
        self.seconds = "120"

    def command(self, *args):
        return [sys.executable, str(self.script), str(self.file), self.seconds]

    @property
    def pids(self):
        return [int(p) for p in self.file.read_text().split()] if self.file.exists() else []

    def started(self):
        return _wait(lambda: self.pids)

    def ended(self):
        return bool(self.pids) and _wait(lambda: not any(_running(p) for p in self.pids), 3)


@pytest.fixture
def place(tmp_path, monkeypatch):
    from database import EvalRunModel, ExportModel, TrainRunModel, TrainerStatusModel
    from trainer import evaluate, runner
    monkeypatch.setenv("MODELS_DIRECTORY", str(tmp_path / "models"))
    monkeypatch.setenv("TRAINER_NAME", "orphan-test")
    monkeypatch.setattr(runner, "POLL_SECONDS", 0.05)
    monkeypatch.setattr(runner, "LOG_SECONDS", 0.05)
    monkeypatch.setattr(runner, "HEARTBEAT_SECONDS", 0.05, raising=False)
    monkeypatch.setattr(runner, "RETRY_PAUSE", 0.05, raising=False)
    monkeypatch.setattr(runner, "_GPU_MONITOR", [type("M", (), {"sample": lambda self, training=False: None})()])
    models = (EvalRunModel, ExportModel, TrainRunModel)
    for m in models:
        m.objects.delete()
    child = Child(tmp_path)
    monkeypatch.setattr(runner, "build_command", child.command)
    monkeypatch.setattr(evaluate, "build_command", child.command)
    yield tmp_path, child
    for pid in child.pids:
        if _running(pid):
            os.kill(pid, signal.SIGKILL)
    for m in models:
        m.objects.delete()
    TrainerStatusModel.objects(key="orphan-test").delete()


def _run(tmp_path, **kw):
    from database import ExportModel, TrainRunModel
    path = tmp_path / "e.zip"
    with zipfile.ZipFile(path, "w") as zf:
        for name, text in {"data.yaml": "names: ['x']\n", "d/train/images/a.jpg": "A", "d/val/images/b.jpg": "B",
                           "d/train/labels/a.txt": "0 0.5 0.5 0.1 0.1\n", "d/val/labels/b.txt": "0 0.5 0.5 0.1 0.1\n"}.items():
            zf.writestr(name, text)
    export = ExportModel(dataset_id=1, path=str(path)).save()
    return TrainRunModel(name="r", creator="x", export_id=export.id, dataset_id=1, task="detect", epochs=3,
                         status="running", worker="orphan-test", params={"model": "m.pt", "epochs": 3}, **kw).save()


def _evaluation(tmp_path):
    from database import EvalRunModel
    run = _run(tmp_path, model_name="trained/m.pt")
    os.makedirs(tmp_path / "models" / "trained")
    (tmp_path / "models" / "trained" / "m.pt").write_text("w")
    return EvalRunModel(run_id=run.id, export_id=run.export_id, creator="x", task="detect", split="val",
                        status="running", worker="orphan-test", params={"imgsz": 640}, model_name="trained/m.pt").save()


def _in_thread(fn, *args):
    """Runs it; returns (thread, [what it raised])."""
    raised = []

    def go():
        try:
            fn(*args)
        except Exception as e:
            raised.append(e)
    thread = threading.Thread(target=go, daemon=True)
    thread.start()
    return thread, raised


def _files(tmp_path):
    root = tmp_path / "models" / ".training"
    found = []
    for name in os.listdir(root) if root.is_dir() else []:
        found += [f"shared/{n}" for n in os.listdir(root / name)] if name == "shared" else [name]
    return sorted(found)


# ---- the record is removed meanwhile

def test_a_training_whose_record_is_removed_ends(place):
    from trainer import runner
    tmp_path, child = place
    run = _run(tmp_path)
    thread, raised = _in_thread(runner.execute, run)
    assert child.started()
    type(run).objects(id=run.id).delete()
    thread.join(10)
    assert not thread.is_alive() and not raised
    assert child.ended()
    assert _files(tmp_path) == []           # its folder, and the data nothing else uses


def test_an_evaluation_whose_record_is_removed_ends(place):
    from trainer import evaluate
    tmp_path, child = place
    ev = _evaluation(tmp_path)
    thread, raised = _in_thread(evaluate.execute_eval, ev)
    assert child.started()
    type(ev).objects(id=ev.id).delete()
    thread.join(10)
    assert not thread.is_alive() and not raised
    assert child.ended() and _files(tmp_path) == []


def test_removed_while_unpacking_never_starts(place, monkeypatch):
    from trainer import runner, shared_data
    tmp_path, child = place
    run = _run(tmp_path)
    ensure = shared_data.ensure

    def removed_meanwhile(*args):
        type(run).objects(id=run.id).delete()
        return ensure(*args)
    monkeypatch.setattr(shared_data, "ensure", removed_meanwhile)
    thread, raised = _in_thread(runner.execute, run)
    thread.join(3)
    started = bool(child.pids)
    assert not thread.is_alive() and not raised and not started and _files(tmp_path) == []


def test_removed_while_its_results_are_packed(place, monkeypatch):
    """The page's delete of a running one asks the trainer: also at the very end."""
    from trainer import runner
    tmp_path, child = place
    child.seconds = "0"
    run = _run(tmp_path)

    def pack(run_):
        type(run).objects(id=run.id).update(set__stop_requested=True, set__delete_requested=True)
    monkeypatch.setattr(runner, "package", pack)
    runner.execute(run)
    assert type(run).objects(id=run.id).first() is None and _files(tmp_path) == []


# ---- the database is away for a moment / anything else goes wrong

def _failing(times, error):
    left = [times]

    def fail(real):
        def call(*args, **kwargs):
            if left[0] > 0:
                left[0] -= 1
                raise error
            return real(*args, **kwargs)
        return call
    return fail, left


@pytest.mark.parametrize("kind", ["training", "evaluation"])
def test_a_moment_without_the_database_changes_nothing(place, monkeypatch, kind):
    from pymongo.errors import AutoReconnect
    from database import EvalRunModel, TrainRunModel
    from trainer import evaluate, runner
    tmp_path, child = place
    child.seconds = "1.5"
    failures = 6
    if kind == "training":
        row, model, go = _run(tmp_path), TrainRunModel, runner.execute
    else:                      # it looks once a second
        child.seconds, failures = "3.5", 2
        row, model, go = _evaluation(tmp_path), EvalRunModel, evaluate.execute_eval
    thread, raised = _in_thread(go, row)
    assert child.started()
    fail, left = _failing(failures, AutoReconnect("connection closed"))
    for name in ("reload", "update"):
        monkeypatch.setattr(model, name, fail(getattr(model, name)))
    assert _wait(lambda: left[0] == 0, 5)
    assert not raised and _running(child.pids[0])    # still at it
    thread.join(15)
    assert not thread.is_alive() and not raised
    # to its own end (this stand-in makes no results)
    assert model.objects(id=row.id).first().status == "failed" and child.ended()


@pytest.mark.parametrize("kind", ["training", "evaluation"])
def test_whatever_goes_wrong_the_program_has_ended(place, monkeypatch, kind):
    from database import EvalRunModel, TrainRunModel
    from trainer import evaluate, runner
    tmp_path, child = place
    if kind == "training":
        row, model, go = _run(tmp_path), TrainRunModel, runner.execute
    else:
        row, model, go = _evaluation(tmp_path), EvalRunModel, evaluate.execute_eval
    thread, raised = _in_thread(go, row)
    assert child.started()

    def broken(*args, **kwargs):
        raise RuntimeError("something else")
    monkeypatch.setattr(model, "reload", broken)
    thread.join(10)
    assert not thread.is_alive() and raised
    assert child.ended()


# ---- alive while it unpacks and packs

def _alive_during(monkeypatch, module, name):
    """Replaces a slow step: was the trainer seen as alive at its end, when
    the last sign of life before it is a minute old?"""
    import importlib
    from database import TrainerStatusModel
    api = importlib.import_module("webserver.api.train")
    real, seen = getattr(module, name), []

    def slow(*args, **kwargs):
        old = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None) - datetime.timedelta(seconds=60)
        TrainerStatusModel.objects(key="orphan-test").update_one(upsert=True, set__seen_at=old)
        time.sleep(0.5)
        seen.append(api._trainer_alive("orphan-test"))
        return real(*args, **kwargs)
    monkeypatch.setattr(module, name, slow)
    return seen


def test_a_trainer_that_unpacks_or_packs_is_alive(place, monkeypatch):
    from trainer import evaluate, runner, shared_data
    tmp_path, child = place
    child.seconds = "0"
    unpacking = _alive_during(monkeypatch, shared_data, "ensure")
    packing = _alive_during(monkeypatch, runner, "package")
    runner.execute(_run(tmp_path))
    evaluating = _alive_during(monkeypatch, evaluate, "unpack_part")
    evaluate.execute_eval(_evaluation(tmp_path))
    assert (unpacking, packing, evaluating) == ([True], [True], [True])


def test_the_signs_of_life_stop_with_it(place):
    from trainer import runner
    tmp_path, child = place
    child.seconds = "0"
    runner.execute(_run(tmp_path))
    assert not [t for t in threading.enumerate() if t.name == "trainer-beat"]


# ---- after a restart

def test_recover_removes_what_was_to_be_removed_with_its_data(place):
    from trainer import runner
    tmp_path, _ = place
    run = _run(tmp_path, delete_requested=True)
    os.makedirs(runner.work_dir(run.id))
    runner.LocalIO(run).prepare(runner.work_dir(run.id), False)
    assert len(_files(tmp_path)) == 2
    runner.recover()
    assert type(run).objects(id=run.id).first() is None
    assert _files(tmp_path) == []


def test_recover_evals_removes_the_unpacked_images(place):
    from trainer import evaluate
    tmp_path, _ = place
    cut_off, stopped = _evaluation(tmp_path), None
    stopped = type(cut_off)(run_id=1, export_id=1, creator="x", task="detect", split="val", status="stopped").save()
    waiting = type(cut_off)(run_id=1, export_id=1, creator="x", task="detect", split="val", status="queued").save()
    for ev in (cut_off, stopped, waiting):
        os.makedirs(os.path.join(evaluate.eval_dir(ev.id), "data", "d"))
        open(os.path.join(evaluate.eval_dir(ev.id), "eval.log"), "w").close()
    evaluate.recover_evals()
    left = {ev.id: sorted(os.listdir(evaluate.eval_dir(ev.id))) for ev in (cut_off, stopped)}
    assert left == {cut_off.id: ["eval.log"], stopped.id: ["eval.log"]}   # the output stays
    assert type(cut_off).objects(id=cut_off.id).first().status == "failed"
    assert type(cut_off).objects(id=stopped.id).first().status == "stopped"
