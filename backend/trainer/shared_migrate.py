"""Runs from before the shared training data (shared_data.py): each has a
copy of its export of its own in .training/run-<id>/data. This finds the
copies that are the same and, when asked to, keeps one of each in
.training/shared and makes the runs' data/ links to it.

    python -m trainer.shared_migrate            # only counts and reports
    python -m trainer.shared_migrate --apply    # merges

Nothing is ever removed on a guess:
- a run that is queued or running, and a folder without a run record, is
  left exactly as it is;
- a copy is removed only after another copy with the same content, checked
  file by file (every byte read), is in place in the shared folder;
- a copy whose export file still exists is first checked against that file
  (names, sizes and checksums of everything in the zip);
- a copy whose export is gone, or differs from it, is the only one of its
  kind: it is moved into the shared folder under a name of its own, never
  removed. Two such copies are merged only when their content is the same.
Ultralytics' label caches (*.cache), which it rebuilds, are not compared.
"""
import hashlib
import json
import os
import shutil
import sys
import zipfile
import zlib

from . import shared_data

BLOCK = 1024 * 1024
IGNORED = (".cache",)
_OURS = (shared_data.COMPLETE, shared_data.META)


def _files(root):
    """{relative path: size} of a copy (not what is not part of the export)."""
    found = {}
    for folder, dirs, files in os.walk(root):
        dirs.sort()
        for f in sorted(files):
            if f.endswith(IGNORED) or (folder == root and f in _OURS):
                continue
            path = os.path.join(folder, f)
            found[os.path.relpath(path, root).replace(os.sep, "/")] = os.path.getsize(path)
    return found


def tree_size(root):
    return sum(os.path.getsize(os.path.join(folder, f)) for folder, _, files in os.walk(root) for f in files)


def listing_signature(root):
    """Names and sizes only: quick, for the report."""
    h = hashlib.sha256()
    for name, size in sorted(_files(root).items()):
        h.update(f"{name}\0{size}\n".encode())
    return h.hexdigest()


def content_signature(root):
    """Names and content of every file: two copies with the same one are the same."""
    h = hashlib.sha256()
    for name in sorted(_files(root)):
        one = hashlib.sha256()
        with open(os.path.join(root, name), "rb") as fp:
            for block in iter(lambda: fp.read(BLOCK), b""):
                one.update(block)
        h.update(f"{name}\0{one.hexdigest()}\n".encode())
    return h.hexdigest()


def _crc(path):
    crc = 0
    with open(path, "rb") as fp:
        for block in iter(lambda: fp.read(BLOCK), b""):
            crc = zlib.crc32(block, crc)
    return crc & 0xFFFFFFFF


def matches_export(root, zip_path):
    """Whether a copy is exactly what the export file unpacks to: the same
    files, each with the size and the checksum the zip records."""
    try:
        with zipfile.ZipFile(zip_path) as zf:
            members = {i.filename: i for i in zf.infolist() if not i.is_dir()}
    except (OSError, zipfile.BadZipFile):
        return False
    files = _files(root)
    if set(files) != set(members):
        return False
    for name, info in members.items():
        if files[name] != info.file_size or _crc(os.path.join(root, name)) != info.CRC:
            return False
    return True


def survey():
    """What there is, without changing or reading the content of anything.
    Returns {"rows": [one per run folder], "groups": [...], "saving": bytes}."""
    runner = shared_data._runner()
    db = runner._db()
    root = shared_data.training_root()
    rows = []
    for name in sorted(os.listdir(root)) if os.path.isdir(root) else []:
        if not name.startswith("run-") or not name[4:].isdigit():
            continue
        work = os.path.join(root, name)
        data = shared_data.data_link(work)
        run = db.TrainRunModel.objects(id=int(name[4:])).first()
        export = db.ExportModel.objects(id=run.export_id).first() if run is not None else None
        row = {
            "run": int(name[4:]), "work": work, "record": run is not None,
            "status": run.status if run is not None else None,
            "export_id": run.export_id if run is not None else None,
            "export_path": export.path if export is not None and export.path and os.path.isfile(export.path) else None,
            "kind": "link" if os.path.islink(data) else ("own" if os.path.isdir(data) else "none"),
        }
        if row["kind"] == "own":
            row["bytes"] = tree_size(data)
            row["files"] = len(_files(data))
            row["listing"] = listing_signature(data)
        # left alone: no record (nobody knows what it is), or it may be in use right now
        row["skip"] = ("no run record" if run is None
                       else "queued or running" if run.status in ("queued", "running") else None)
        rows.append(row)
    groups = {}
    for row in rows:
        if row["kind"] == "own" and not row["skip"]:
            groups.setdefault((row["export_id"], row["listing"]), []).append(row)
    listed = [{"export_id": key[0], "runs": [r["run"] for r in g], "bytes_each": g[0]["bytes"], "files": g[0]["files"],
               "export_exists": g[0]["export_path"] is not None, "saving": g[0]["bytes"] * (len(g) - 1)}
              for key, g in groups.items()]
    listed.sort(key=lambda g: -g["saving"])
    return {"rows": rows, "groups": listed, "saving": sum(g["saving"] for g in listed)}


def _target(row, data):
    """Where a run's copy belongs in the shared folder, after checking what
    it is: (folder, export size, export time)."""
    if row["export_path"] and matches_export(data, row["export_path"]):
        stat = os.stat(row["export_path"])
        key = f"export-{row['export_id']}-{stat.st_size}-{int(stat.st_mtime)}"
        return os.path.join(shared_data.shared_root(), key), stat.st_size, int(stat.st_mtime)
    # the export is gone, or is no longer what this was unpacked from
    key = f"export-{row['export_id']}-legacy-{content_signature(data)[:16]}"
    return os.path.join(shared_data.shared_root(), key), None, None


def merge(apply=False, log=print):
    """Merge the copies that are the same. Without ``apply`` it only says
    what it would do (and still checks the content). Returns the bytes freed
    (or that would be)."""
    freed = 0
    first = {}       # shared folder -> where its content is now (dry run: still in a run's folder)
    signatures = {}  # folder -> its content signature (each is read once)

    def signature(folder):
        if folder not in signatures:
            signatures[folder] = content_signature(folder)
        return signatures[folder]

    for row in survey()["rows"]:
        if row["kind"] != "own":
            continue
        if row["skip"]:
            log(f"run {row['run']}: left as it is ({row['skip']})")
            continue
        data = shared_data.data_link(row["work"])
        target, size, mtime = _target(row, data)
        name = os.path.basename(target)
        kept = target if shared_data.is_complete(target) else first.get(target)
        if kept is None:
            log(f"run {row['run']}: its copy becomes the shared one ({name})")
            first[target] = data
            if apply:
                os.makedirs(shared_data.shared_root(), exist_ok=True)
                if os.path.isdir(target):  # half done, never completed: not a copy of anything
                    shutil.rmtree(target)
                os.rename(data, target)
                shared_data.seal(target, row["export_id"], size, mtime)
                shared_data.link(row["work"], target)
                first[target] = target
            continue
        # a copy is already there: this one goes only if it is the same, byte for byte
        if signature(kept) != content_signature(data):
            log(f"run {row['run']}: NOT merged, its copy differs from {name}; left as it is")
            continue
        freed += row["bytes"]
        log(f"run {row['run']}: same as {name}, {row['bytes'] / 1e9:.2f} GB freed")
        if apply:
            shared_data.link(row["work"], target)  # removes the run's own copy, then links
    return freed


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    db = shared_data._runner()._db()
    db.connect_mongo("trainer-shared-migrate")
    report = survey()
    if "--json" in argv:
        print(json.dumps(report, default=str))
        return
    for g in report["groups"]:
        print(f"export #{g['export_id']} ({'file exists' if g['export_exists'] else 'FILE GONE'}): "
              f"runs {g['runs']}, {g['bytes_each'] / 1e9:.2f} GB each, could free {g['saving'] / 1e9:.2f} GB")
    print(f"by names and sizes: about {report['saving'] / 1e9:.1f} GB could be freed")
    freed = merge(apply="--apply" in argv)
    print(f"{'freed' if '--apply' in argv else 'would free (content checked)'}: {freed / 1e9:.1f} GB")


if __name__ == "__main__":
    main()
