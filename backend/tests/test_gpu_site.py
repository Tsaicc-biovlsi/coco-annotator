"""The graphics card is shared by the site's own models (SAM, YOLO) and its
trainer: what the site holds is not "used outside this site", and models
nobody uses for a while leave the card."""
import os
import time

import pytest
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
GB = 1024


def _env(file, service):
    with open(os.path.join(ROOT, file), encoding="utf-8") as fp:
        return yaml.safe_load(fp)["services"][service]["environment"]


def test_both_trainers_take_the_same_gpu_settings():
    here = _env("docker-compose.yml", "trainer")
    there = _env("docker-compose.worker.yml", "trainer-worker")
    for key in ("GPU_BUSY_MEMORY_MB", "GPU_BUSY_UTIL", "GPU_BUSY_CHECK"):
        assert here.get(key) == there[key], key


# ---- what the site holds

def _reading(used, procs=()):
    return {"name": "GPU", "util": 0, "mem_used": used, "mem_total": 12 * GB,
            "procs": [{"pid": p, "name": "[Not Found]", "mem": m} for p, m in procs]}


def test_the_sites_own_models_are_not_someone_else():
    from trainer import gpu
    now = {}
    mon = gpu.Monitor(reader=lambda: now, own=lambda: {"pid": 77, "mem": 100, "at": time.time()})
    # SAM + YOLO + the CUDA context: 3 GB, the desktop 60 MB
    now.update(_reading(3 * GB + 60, [(77, 3 * GB)]))
    got = mon.sample()
    assert got["busy"] is False and got["site_mem"] == 3 * GB
    assert got["procs"][0]["site"] is True
    # someone else's 2.5 GB on top of it
    now.update(_reading(5 * GB + 572, [(77, 3 * GB), (88, 2 * GB + 512)]))
    got = mon.sample()
    assert got["busy"] is True and [p.get("site", False) for p in got["procs"]] == [True, False]


def test_processes_not_listed_what_the_site_says_is_taken_while_it_is_fresh():
    from trainer import gpu
    own = {"pid": None, "mem": 3 * GB, "at": time.time()}
    mon = gpu.Monitor(reader=lambda: _reading(3 * GB + 60), own=lambda: own)
    assert mon.sample()["busy"] is False
    own["at"] -= 3600           # the site stopped long ago: that memory is someone else's
    assert mon.sample()["busy"] is True
    own.update(pid=77, at=time.time())   # its process is not on the card any more
    mon = gpu.Monitor(reader=lambda: _reading(3 * GB + 60, [(88, 3 * GB)]), own=lambda: own)
    assert mon.sample()["busy"] is True


def test_a_long_pre_annotation_is_the_sites_work():
    """High use for a while counts as someone else's, not while the site's
    own model is what runs."""
    from trainer import gpu
    own = {"pid": 77, "mem": GB, "at": time.time(), "used_at": time.time()}
    mon = gpu.Monitor(reader=lambda: dict(_reading(GB + 60, [(77, GB)]), util=95), own=lambda: own)
    assert not any(mon.sample()["busy"] for _ in range(5))
    own["used_at"] -= 600                         # its models have been idle: another program
    assert [mon.sample()["busy"] for _ in range(3)] == [False, False, True]


def test_the_trainer_asks_the_database_what_the_site_holds(monkeypatch):
    from database import SiteGpuModel
    from trainer import gpu, runner
    monkeypatch.setattr(runner, "_GPU_MONITOR", [])
    monkeypatch.setattr(gpu, "read", lambda: _reading(3 * GB + 60, [(77, 3 * GB)]))
    SiteGpuModel.objects.delete()
    assert runner.gpu_monitor().sample()["busy"] is True
    SiteGpuModel.report(77, 3 * GB)
    assert runner.gpu_monitor().sample()["busy"] is False
    SiteGpuModel.objects.delete()


def test_the_site_finds_its_own_process(monkeypatch):
    """nvidia-smi in a container lists host process numbers: the site's is
    the one that appeared when it began to use the card."""
    from database import SiteGpuModel
    from webserver.util.gpu_use import GpuUse
    apps, state = [(5, 900)], {"on": False, "reserved": 0}
    use = GpuUse(apps=lambda: list(apps), torch_state=lambda: (state["on"], state["reserved"]))
    use.before()
    use.publish()
    assert SiteGpuModel.objects.count() == 0      # the card is not used: nothing to say
    state.update(on=True, reserved=1000)
    apps[:] = [(5, 900), (42, 1240)]
    use.publish()
    row = SiteGpuModel.objects.first()
    assert (row.pid, row.mem) == (42, 1240)
    # the models are released: the context stays, and is still the site's
    state["reserved"] = 0
    apps[:] = [(5, 900), (42, 228)]
    use.publish()
    row.reload()
    assert (row.pid, row.mem) == (42, 228)
    SiteGpuModel.objects.delete()


def test_no_process_list_the_context_is_estimated():
    from database import SiteGpuModel
    from webserver.util.gpu_use import CONTEXT_MB, GpuUse
    use = GpuUse(apps=lambda: [], torch_state=lambda: (True, 1000))
    use.before()
    use.publish()
    row = SiteGpuModel.objects.first()
    assert row.pid is None and row.mem == 1000 + CONTEXT_MB
    SiteGpuModel.objects.delete()


# ---- models nobody uses leave the card

@pytest.fixture
def yolo_service(tmp_path):
    from webserver.util.yolo import YoloService
    (tmp_path / "a.pt").write_bytes(b"x")
    service = YoloService(str(tmp_path))
    service._models["a.pt"] = (os.path.getmtime(tmp_path / "a.pt"), object())
    service.last_used = 1000.0
    return service


def test_idle_yolo_models_are_released(yolo_service):
    assert yolo_service.release_idle(600, now=1599.0) is False and yolo_service._models
    assert yolo_service.release_idle(600, now=1601.0) is True and not yolo_service._models
    assert yolo_service.release_idle(600, now=9999.0) is False    # nothing there


def test_never_while_a_run_uses_them(yolo_service):
    with yolo_service.in_use():
        assert yolo_service.release_idle(600, now=time.time() + 9999) is False
        assert yolo_service._models
    # the idle time starts when it ends
    assert yolo_service.release_idle(600, now=time.time() + 500) is False
    assert yolo_service.release_idle(600, now=time.time() + 700) is True


def test_a_whole_dataset_run_holds_the_models(world, monkeypatch):
    from database import DatasetModel
    from webserver.util import preannotate
    seen = []

    def predict(*args, **kwargs):
        seen.append(preannotate.yolo.release_idle(0.001, now=time.time() + 9999))
        return []
    monkeypatch.setattr(preannotate.yolo, "predict", predict)
    monkeypatch.setitem(preannotate.yolo._models, "held.pt", (0, object()))
    dataset = DatasetModel.objects(id=world["dataset"]["id"]).first()
    preannotate.annotate_dataset(dataset, "held.pt", skip_annotated=False, background=False)
    assert seen and not any(seen) and "held.pt" in preannotate.yolo._models


def test_idle_sam_is_released_and_loaded_again(tmp_path):
    from webserver.util.sam import SamService
    service = SamService("/x/sam2.1_b.pt", "vit_b", "cpu")
    service._predictor, service._backend, service._current = object(), "sam2", 7
    service._cache[7] = "features"        # kept in ordinary memory: may stay
    service.last_used = 1000.0
    assert service.release_idle(600, now=1500.0) is False
    assert service.release_idle(600, now=1700.0) is True
    assert service._predictor is None and service._current is None and 7 in service._cache
    # the original SAM keeps its features on the card
    service._predictor, service._backend = object(), "sam1"
    assert service.release_idle(600, now=1700.0) is True and not service._cache


def test_idle_time_setting(monkeypatch):
    from config import Config
    from webserver.util import gpu_use
    assert Config.MODEL_IDLE_MINUTES == 10
    calls = []

    class Service:
        def release_idle(self, seconds, now=None):
            calls.append(seconds)
            return True
    published = []
    gpu_use.check_idle([Service(), Service()], publish=lambda: published.append(1))
    assert calls == [600, 600] and published == [1]
    monkeypatch.setattr(Config, "MODEL_IDLE_MINUTES", 0)      # never
    gpu_use.check_idle([Service()], publish=lambda: None)
    assert calls == [600, 600]
    web = _env("docker-compose.yml", "webserver")
    assert web["MODEL_IDLE_MINUTES"] == "${MODEL_IDLE_MINUTES:-10}"
