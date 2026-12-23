"""Training data shared between runs: an export is unpacked once.

Every training used to unpack its export into its own folder
(.training/run-<id>/data) and keep it, for going on later and for the
evaluations: training on one export five times kept five copies. Now the
export is unpacked once into .training/shared/<key> and a run's data/ is a
link to it. The key names the export file itself (its id, size and time), so
another file never passes for it.

A shared copy stays as long as anything may use it: a run whose data/ links
to it (whatever its state), or a run that is queued or running on its
export. It goes when the last such run is removed. When it is gone and
needed again, it is unpacked again from the export; when the export is gone
too, the run says so.

Runs from before (a folder of their own instead of a link) keep working as
they are; trainer/shared_migrate.py merges them.
"""
import json
import logging
import os
import shutil

logger = logging.getLogger("trainer")

#: an unpacked export is complete when it has this file (written last)
COMPLETE = ".complete"
#: what it was unpacked from: {"export_id", "size", "mtime"}
META = ".shared.json"


def _runner():
    from . import runner
    return runner


def training_root():
    return os.path.join(_runner().models_dir(), ".training")


def shared_root():
    return os.path.join(training_root(), "shared")


def export_key(export):
    """The folder name of an export's shared copy (None: the file is gone)."""
    try:
        stat = os.stat(export.path)
    except (OSError, TypeError):
        return None
    return f"export-{export.id}-{stat.st_size}-{int(stat.st_mtime)}"


def is_complete(path):
    return os.path.isfile(os.path.join(path, COMPLETE))


def read_meta(path):
    try:
        with open(os.path.join(path, META), encoding="utf-8") as fp:
            return json.load(fp)
    except (OSError, ValueError):
        return {}


def seal(path, export_id, size=None, mtime=None):
    """Mark an unpacked export as complete and say what it came from."""
    with open(os.path.join(path, META), "w", encoding="utf-8") as fp:
        json.dump({"export_id": export_id, "size": size, "mtime": mtime}, fp)
    open(os.path.join(path, COMPLETE), "w").close()


def ensure(export, task):
    """The shared, unpacked copy of an export (unpacked now if it is not
    there or was left half done). ``export``: its record, the file exists."""
    key = export_key(export)
    if key is None:
        raise ValueError("the export file no longer exists")
    target = os.path.join(shared_root(), key)
    if is_complete(target):
        os.utime(target)  # recently used
        return target
    os.makedirs(shared_root(), exist_ok=True)
    tmp = f"{target}.tmp-{os.getpid()}"
    try:
        _runner()._unpack(export, tmp, task)
        stat = os.stat(export.path)
        seal(tmp, export.id, stat.st_size, int(stat.st_mtime))
        if os.path.isdir(target):  # half done, from a trainer that was cut off
            shutil.rmtree(target)
        os.rename(tmp, target)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return target


def data_link(work):
    return os.path.join(work, "data")


def clear_data(work):
    """Remove a run's data/ (a link, or a folder of its own from before)."""
    link = data_link(work)
    if os.path.islink(link) or os.path.isfile(link):
        os.remove(link)
    elif os.path.isdir(link):
        shutil.rmtree(link)


def link(work, shared):
    """Make the run's data/ a link to the shared copy. Relative, so it holds
    wherever the models folder is mounted. Returns the link."""
    clear_data(work)
    os.makedirs(work, exist_ok=True)
    os.symlink(os.path.relpath(shared, work), data_link(work))
    return data_link(work)


def linked(work):
    """The shared copy a run's data/ links to (even when it is gone), or
    None: no data, or a folder of its own."""
    link_path = data_link(work)
    if not os.path.islink(link_path):
        return None
    target = os.path.normpath(os.path.join(work, os.readlink(link_path)))
    return target if os.path.dirname(target) == os.path.normpath(shared_root()) else None


def users(shared):
    """The run folders whose data/ links to this shared copy."""
    root = training_root()
    shared = os.path.normpath(shared)
    found = []
    for name in sorted(os.listdir(root)) if os.path.isdir(root) else []:
        work = os.path.join(root, name)
        if name.startswith("run-") and linked(work) == shared:
            found.append(work)
    return found


def _waiting_runs(export_id, but=None):
    """Runs queued or running on this export (they may not have linked yet)."""
    if export_id is None:
        return 0
    runs = _runner()._db().TrainRunModel.objects(export_id=export_id, status__in=("queued", "running"))
    if but is not None:
        runs = runs.filter(id__ne=but)
    return runs.count()


def release(shared, but_run=None):
    """Remove a shared copy if nothing uses it any more: no run's data/ links
    to it and no run is queued or running on its export. True when removed.
    ``but_run``: a run that is being removed (it does not count)."""
    if not shared or not os.path.isdir(shared):
        return False
    if os.path.dirname(os.path.normpath(shared)) != os.path.normpath(shared_root()):
        return False  # never anything outside the shared folder
    if users(shared):
        return False
    try:
        if _waiting_runs(read_meta(shared).get("export_id"), but=but_run):
            return False
    except Exception as e:  # cannot tell: keep it
        logger.warning("shared data %s kept (could not ask the database: %s)", shared, e)
        return False
    shutil.rmtree(shared, ignore_errors=True)
    return True


def remove_run(run_id):
    """Remove a run's folder; its shared data goes with it when this was the
    last run using it."""
    work = _runner().work_dir(run_id)
    shared = linked(work)
    shutil.rmtree(work, ignore_errors=True)
    if shared:
        release(shared, but_run=run_id)
