"""How full the disks are, what the files this site keeps adding take
(exports, training results and database backups), and when the last backup
was made. Only measures: nothing is ever deleted from here.
"""
import datetime
import os
import re
import shutil
import threading
import time

from config import Config
from database import DatasetModel

_CACHE_SECONDS = 300
_lock = threading.Lock()
_cache = {'at': 0.0, 'value': None}


def level_of(percent):
    """ok | warning (admin panel) | critical (shown to admins on every page)."""
    if percent >= Config.STORAGE_CRITICAL_PERCENT:
        return 'critical'
    if percent >= Config.STORAGE_WARN_PERCENT:
        return 'warning'
    return 'ok'


def locations():
    return [('datasets', Config.DATASET_DIRECTORY), ('models', Config.MODELS_DIRECTORY),
            ('backups', Config.BACKUP_DIRECTORY)]


def disks():
    """The disks holding datasets, models and backups (one entry per disk:
    folders on the same one are listed together). Cheap: no files are read."""
    by_device, missing = {}, []
    for name, path in locations():
        try:
            device = os.stat(path).st_dev
            usage = shutil.disk_usage(path)
        except OSError:
            missing.append(name)
            continue
        disk = by_device.get(device)
        if disk is None:
            # as `df` counts: of the space ordinary programs can use
            usable = usage.used + usage.free
            percent = round(100.0 * usage.used / usable, 1) if usable else 0.0
            disk = by_device[device] = {'folders': [], 'total': usage.total, 'used': usage.used,
                                        'free': usage.free, 'percent': percent, 'level': level_of(percent)}
        disk['folders'].append(name)
    out = sorted(by_device.values(), key=lambda d: -d['percent'])
    rank = {'ok': 0, 'warning': 1, 'critical': 2}
    worst = max((d['level'] for d in out), key=rank.get, default='ok')
    return {'disks': out, 'missing': missing, 'level': worst,
            'warn_percent': Config.STORAGE_WARN_PERCENT, 'critical_percent': Config.STORAGE_CRITICAL_PERCENT}


#: what scripts/backup.sh names a finished backup (one that is being made, or
#: was cut off, ends in .part), and one made by hand as the README says
_BACKUP = re.compile(r'^coco-.*\.archive\.gz$')


def backup():
    """The last backup that worked: when, how large, and its ``state``: ok |
    late (none for more than BACKUP_WARN_DAYS) | none (never one) | unknown
    (the folder is not visible from here). Reads no files."""
    limit = Config.BACKUP_WARN_DAYS
    out = {'state': 'ok', 'at': None, 'name': None, 'bytes': None, 'days': None, 'warn_days': limit}
    last = None
    try:
        with os.scandir(Config.BACKUP_DIRECTORY) as entries:
            for entry in entries:
                if not _BACKUP.match(entry.name) or not entry.is_file():
                    continue
                stat = entry.stat()
                # (an empty file: the command that was to fill it failed)
                if stat.st_size and (last is None or stat.st_mtime > last[0]):
                    last = (stat.st_mtime, entry.name, stat.st_size)
    except OSError:
        return {**out, 'state': 'unknown'}
    if last is None:
        return {**out, 'state': 'none' if limit > 0 else 'ok'}
    age = max(0.0, (time.time() - last[0]) / 86400)
    at = datetime.datetime.fromtimestamp(last[0], datetime.timezone.utc).replace(tzinfo=None)
    return {**out, 'state': 'late' if 0 < limit < age else 'ok', 'at': at.isoformat(timespec='seconds') + 'Z',
            'name': last[1], 'bytes': last[2], 'days': int(age)}


def overview():
    """What admins are warned about: the disks and the last backup. Cheap."""
    return {**disks(), 'backup': backup()}


def folder_size(path):
    """(bytes, files) under ``path``; links are not followed."""
    size = files = 0
    stack = [path]
    while stack:
        try:
            with os.scandir(stack.pop()) as entries:
                for entry in entries:
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(entry.path)
                        elif entry.is_file(follow_symlinks=False):
                            size += entry.stat(follow_symlinks=False).st_size
                            files += 1
                    except OSError:
                        continue
        except OSError:
            continue
    return size, files


def _export_folders():
    """Every dataset's .exports folder (also of datasets in the trash)."""
    folders = set()
    for directory in DatasetModel.objects.scalar('directory'):
        if directory:
            folders.add(os.path.realpath(os.path.join(directory, '.exports')))
    # and folders left behind by datasets that are gone
    try:
        with os.scandir(Config.DATASET_DIRECTORY) as entries:
            for entry in entries:
                if entry.is_dir(follow_symlinks=False):
                    folders.add(os.path.realpath(os.path.join(entry.path, '.exports')))
    except OSError:
        pass
    return sorted(f for f in folders if os.path.isdir(f))


def _measure(folders):
    size = files = 0
    for folder in folders:
        s, f = folder_size(folder)
        size, files = size + s, files + f
    return {'bytes': size, 'files': files}


def breakdown():
    models = Config.MODELS_DIRECTORY
    return {
        'exports': _measure(_export_folders()),
        # what trainings and evaluations leave: checkpoints, plots, unpacked data
        'training': _measure([os.path.join(models, '.training')]),
        # the finished models copied out of them
        'trained_models': _measure([os.path.join(models, 'trained')]),
        'backups': _measure([Config.BACKUP_DIRECTORY]),
    }


def report(refresh=False):
    """Disks and the breakdown. Measuring folders reads every file's size,
    so it is kept for a few minutes (``refresh`` measures again)."""
    with _lock:
        cached = _cache['value']
        if refresh or cached is None or time.time() - _cache['at'] > _CACHE_SECONDS:
            cached = {'usage': breakdown(), 'measured_at': int(time.time())}
            _cache.update(at=time.time(), value=cached)
    return {**overview(), **cached}


# ---- the export files, one by one ----

def export_kind(export):
    """COCO, or YOLO with its task (as the dataset's export list shows it)."""
    tags = list(export.tags or [])
    return "-".join(str(t) for t in tags[:2]) if tags and tags[0] == "YOLO" else "COCO"


def _waiting(export_ids):
    """{export id: {"queued": n, "running": n}} of the trainings and
    evaluations that wait for an export or are using it now."""
    from database import EvalRunModel, TrainRunModel
    waiting = {}
    for model in (TrainRunModel, EvalRunModel):
        for export_id, status in model.objects(export_id__in=export_ids, status__in=('queued', 'running')) \
                .scalar('export_id', 'status'):
            waiting.setdefault(export_id, {'queued': 0, 'running': 0})[status] += 1
    return waiting


def export_files():
    """Every export: its dataset, kind, size, age, and whether a training or
    an evaluation is queued or running on it (those cannot be deleted)."""
    from database import ExportModel, TrainRunModel
    exports = list(ExportModel.objects.order_by('-id'))
    ids = [e.id for e in exports]
    names = dict(DatasetModel.objects(id__in={e.dataset_id for e in exports}).scalar('id', 'name'))
    waiting = _waiting(ids)
    kept = {}
    for export_id in TrainRunModel.objects(export_id__in=ids).scalar('export_id'):
        kept[export_id] = kept.get(export_id, 0) + 1
    rows = []
    for e in exports:
        try:
            size = os.path.getsize(e.path) if e.path else None
        except OSError:
            size = None   # the record is there, the file is not
        busy = waiting.get(e.id, {'queued': 0, 'running': 0})
        rows.append({
            'id': e.id,
            'dataset_id': e.dataset_id,
            'dataset': names.get(e.dataset_id),   # None: the dataset is gone
            'kind': export_kind(e),
            'bytes': size,
            'created_at': e.created_at.isoformat() + 'Z' if e.created_at else None,
            'queued': busy['queued'],
            'running': busy['running'],
            # trainings made from it (they keep their own unpacked data)
            'trainings': kept.get(e.id, 0),
        })
    return rows


def delete_exports(export_ids):
    """Delete the chosen exports (record and file). One that a training or an
    evaluation is queued or running on is not deleted. Returns
    {"deleted": [ids], "skipped": [{"id", "reason"}], "bytes": freed}."""
    from database import ExportModel
    folders = set(_export_folders())
    waiting = _waiting(list(export_ids))
    deleted, skipped, freed = [], [], 0
    for export_id in export_ids:
        export = ExportModel.objects(id=export_id).first()
        if export is None:
            skipped.append({'id': export_id, 'reason': 'missing'})
            continue
        if export_id in waiting:
            skipped.append({'id': export_id, 'reason': 'in_use'})
            continue
        # the file, only where exports are kept (a dataset's .exports folder)
        path = os.path.realpath(export.path) if export.path else ''
        if path and os.path.isfile(path) and os.path.dirname(path) in folders:
            try:
                size = os.path.getsize(path)
                os.remove(path)
                freed += size
            except OSError:
                skipped.append({'id': export_id, 'reason': 'file'})
                continue
        export.delete()
        deleted.append(export_id)
    if deleted:
        with _lock:
            _cache['value'] = None   # the sizes shown are measured again
    return {'deleted': deleted, 'skipped': skipped, 'bytes': freed}
