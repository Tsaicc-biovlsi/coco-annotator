"""How full the disks are, and what the files this site keeps adding take:
exports, training results and database backups. Only measures: nothing is
ever deleted from here.
"""
import os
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
    return {**disks(), **cached}
