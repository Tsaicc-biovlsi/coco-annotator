"""The website's own use of the graphics card: SAM and the YOLO models.

* What they hold is told to the trainer on the same card (SiteGpuModel), with
  the few hundred MB CUDA takes as soon as it is used and keeps until this
  process ends: trainer/gpu.py does not count it as "used outside this site".
* Models nobody used for MODEL_IDLE_MINUTES leave the card; the next use
  loads them again. Never during a job (a whole-dataset pre-annotation).

One thread does both. It starts with the first model loaded, so a site that
uses none has nothing running.
"""
import gc
import logging
import shutil
import subprocess
import sys
import threading
import time

from config import Config

logger = logging.getLogger('gunicorn.error')

# what CUDA takes for itself, where nvidia-smi does not list the processes
# (measured on an RTX 4070 Ti: 226-228 MB)
CONTEXT_MB = 230
# how often it looks: while models are used / otherwise
BUSY_SECONDS, QUIET_SECONDS = 3, 15
RECENT_SECONDS = 30


def _apps():
    """[(pid, MB)] of the programs on the card, as nvidia-smi lists them."""
    exe = shutil.which("nvidia-smi")
    if not exe:
        return []
    try:
        out = subprocess.run([exe, "--query-compute-apps=pid,used_memory", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return []
    apps = []
    for line in out.stdout.splitlines() if out.returncode == 0 else []:
        try:
            pid, mem = line.split(",")[:2]
            apps.append((int(pid), int(mem)))
        except ValueError:
            pass
    return apps


def _torch_state():
    """(CUDA in use by this process, MB its models hold)."""
    torch = sys.modules.get("torch")
    try:
        if torch is None or not torch.cuda.is_initialized():
            return False, 0
        return True, torch.cuda.memory_reserved() // (1024 * 1024)
    except Exception:  # pragma: no cover - depends on the driver
        return False, 0


class GpuUse:

    def __init__(self, apps=_apps, torch_state=_torch_state):
        self.apps = apps
        self.torch_state = torch_state
        self._pid = None
        self._before = None      # the programs on the card before this one
        self._held = False       # models were on the card (its context stays)
        self._lock = threading.Lock()

    def before(self):
        """Just before models go to the card: who is there already. In a
        container nvidia-smi gives the host's process numbers, which this
        process cannot know of itself: its own is the one that comes next."""
        with self._lock:
            if self._pid is None and not self._held and not self.torch_state()[1]:
                self._before = {pid for pid, _ in self.apps()}

    def _measure(self):
        """(pid or None, MB) this process holds, or None: nothing."""
        on, reserved = self.torch_state()
        if not on or not (reserved or self._held):
            return None
        self._held = True
        apps = dict(self.apps())
        if self._pid is None and self._before is not None:
            new = {pid: mem for pid, mem in apps.items() if pid not in self._before and mem >= reserved}
            if new:
                self._pid = min(new, key=lambda pid: abs(new[pid] - reserved - CONTEXT_MB))
        if self._pid in apps:
            return self._pid, apps[self._pid]
        return self._pid, reserved + CONTEXT_MB

    def publish(self, used_at=0):
        """Tell the trainer (nothing when the card is not used)."""
        from database import SiteGpuModel
        with self._lock:
            held = self._measure()
        if held:
            SiteGpuModel.report(*held, used_at=used_at)


use = GpuUse()
_awake = threading.Event()
_start = threading.Lock()
_thread = None


def before_load():
    try:
        use.before()
    except Exception:  # pragma: no cover - never in the way of the model
        logger.exception("Could not look at the graphics card")


def wake():
    """A model is loaded or used: look soon (and start looking)."""
    global _thread
    with _start:
        if _thread is None or not _thread.is_alive():
            _thread = threading.Thread(target=_watch, name="gpu-use", daemon=True)
            _thread.start()
    _awake.set()


def _empty_cache():
    gc.collect()
    torch = sys.modules.get("torch")
    if torch is not None and _torch_state()[0]:
        torch.cuda.empty_cache()


def check_idle(services, publish):
    """Release what nobody used for MODEL_IDLE_MINUTES (0: never)."""
    seconds = Config.MODEL_IDLE_MINUTES * 60
    if seconds <= 0:
        return
    if any([service.release_idle(seconds) for service in services]):
        _empty_cache()
        publish()


def _watch():
    from .sam import sam
    from .yolo import yolo
    services = [sam, yolo]

    def used_at():
        return time.time() if any(s.in_use_now for s in services) else max(s.last_used for s in services)

    def publish():
        use.publish(used_at())
    while True:
        try:
            check_idle(services, publish)
            publish()
        except Exception:  # the database is away for a moment
            logger.exception("The site's use of the graphics card")
        if time.time() - used_at() < RECENT_SECONDS:
            time.sleep(BUSY_SECONDS)
        else:
            _awake.wait(QUIET_SECONDS)
        _awake.clear()


def forget():
    """The website starts: what an earlier process held is gone."""
    from database import SiteGpuModel
    SiteGpuModel.objects.delete()
