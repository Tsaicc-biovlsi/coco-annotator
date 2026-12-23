"""This server's trainer reports its GPU's use while it trains (as the
trainers on other servers do), not only while it waits for work."""
import pytest

READING = {"name": "RTX 4070 Ti", "util": 87, "mem_used": 9100, "mem_total": 12282, "procs": []}


class _Run:
    id = 4242
    export_id = 987654321
    task = "detect"
    stop_requested = False

    def __init__(self):
        self.updates = []

    def reload(self, *fields):
        return self

    def update(self, **fields):
        self.updates.append(fields)


class _Out:
    version = 0

    def tail(self):
        return ""


@pytest.fixture
def trainer(monkeypatch):
    from database import TrainerStatusModel
    from trainer import gpu as gpu_mod
    from trainer import runner
    monkeypatch.setenv("TRAINER_NAME", "gpu-local-test")
    assert runner.trainer_name() == "gpu-local-test"
    reading = dict(READING)
    monkeypatch.setattr(runner, "_GPU_MONITOR", [gpu_mod.Monitor(reader=lambda: dict(reading) if reading else None)])
    runner.heartbeat("RTX 4070 Ti", run_id=4242, gpu=None)
    yield runner, reading, lambda: TrainerStatusModel.objects(key="gpu-local-test").first()
    TrainerStatusModel.objects(key="gpu-local-test").delete()


def test_training_reports_gpu_use(trainer):
    runner, reading, status = trainer
    assert status().gpu is None
    io = runner.LocalIO(_Run())
    io.poll(lambda: [], _Out(), force=True)
    gpu = status().gpu
    assert gpu["util"] == 87 and gpu["mem_used"] == 9100 and gpu["mem_total"] == 12282
    assert gpu["busy"] is False  # its own training is not "used elsewhere"


def test_gpu_is_read_every_few_seconds_not_every_poll(trainer, monkeypatch):
    runner, reading, status = trainer
    clock = [1000.0]
    monkeypatch.setattr(runner.time, "monotonic", lambda: clock[0])
    io = runner.LocalIO(_Run())
    io.poll(lambda: [], _Out(), force=True)
    reading["util"] = 12
    clock[0] += runner.POLL_SECONDS
    io.poll(lambda: [], _Out(), force=True)
    assert status().gpu["util"] == 87          # kept: not read again yet
    clock[0] += runner.GPU_SECONDS
    io.poll(lambda: [], _Out(), force=True)
    assert status().gpu["util"] == 12


def test_no_nvidia_smi_means_unknown_and_training_goes_on(trainer):
    runner, reading, status = trainer
    reading.clear()
    io = runner.LocalIO(_Run())
    assert io.poll(lambda: [], _Out(), force=True) is False
    assert status().gpu is None


def test_site_shows_it_while_training(trainer):
    runner, reading, status = trainer
    from webserver.api import train as _  # noqa: F401
    import importlib
    api = importlib.import_module("webserver.api.train")
    runner.LocalIO(_Run()).poll(lambda: [], _Out(), force=True)
    shown = api._gpu_of(status())
    assert shown["util"] == 87 and shown["busy"] is False
