"""A finished training, measured on another export: Ultralytics' validation
of its best weights on one part (train / val / test) of a YOLO export, run by
this server's trainer between trainings (it uses the same GPU).

    python -m trainer.evaluate <config.json>     (the child process)

A new split of the same pictures mostly holds pictures the model was trained
on, which makes the numbers look better than they are: they are counted by
file name (exports name them the same way), and can be left out.
"""
import datetime
import hashlib
import json
import logging
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
import zipfile

import yaml

from .runner import (LogFollower, _db, archive_path, beating, database_errors, end_program, heartbeat, interrupt,
                     last_weights, models_dir, patiently, trainer_name, work_dir)

logger = logging.getLogger("trainer.evaluate")

PARTS = ("train", "val", "test")
IMAGE_EXTENSIONS = (".bmp", ".dng", ".jpeg", ".jpg", ".mpo", ".png", ".tif", ".tiff", ".webp")
_AUGMENTED = re.compile(r"_aug\d+$")
_YOLO_IMAGE = re.compile(r"(?:^|/)(train|val|test)/images/[^/]+$")
_CLASSIFY_IMAGE = re.compile(r"^[^/]+/(train|val|test)/[^/]+/[^/]+$")
#: classify exports that were not split: <root>/<class>/<image>
_CLASSIFY_UNSPLIT = re.compile(r"^[^/]+/[^/]+/[^/]+$")
RESULT = "result.json"
#: exit code of the child when it has written why it cannot go on
EXIT_REFUSED = 3


class Refused(Exception):
    """This model cannot be measured on this data; the message says why."""


def eval_dir(eval_id):
    # hidden: the models page lists every .pt it finds, not these
    return os.path.join(models_dir(), ".training", f"eval-{eval_id}")


def _last_in_archive(run_id):
    """last.pt inside the run's results zip (a remote training only sends that): its name, or None."""
    try:
        with zipfile.ZipFile(archive_path(run_id)) as zf:
            return next((n for n in zf.namelist() if n.endswith("/weights/last.pt")), None)
    except (OSError, zipfile.BadZipFile):
        return None


def has_last(run_id):
    return os.path.isfile(last_weights(run_id)) or _last_in_archive(run_id) is not None


def last_model(run_id, folder):
    """The path of a run's last.pt, taken out of its results zip into
    ``folder`` when that is the only copy."""
    path = last_weights(run_id)
    if os.path.isfile(path):
        return path
    member = _last_in_archive(run_id)
    if member is None:
        raise Refused("last.pt of this training no longer exists")
    target = os.path.join(folder, "last.pt")
    with zipfile.ZipFile(archive_path(run_id)) as zf, zf.open(member) as src, open(target, "wb") as dst:
        shutil.copyfileobj(src, dst)
    return target


def is_image(name):
    return name.lower().endswith(IMAGE_EXTENSIONS)


def seen_key(path):
    """What identifies a picture across exports; a picture's augmented
    versions (<name>_aug1) are that picture."""
    return _AUGMENTED.sub("", os.path.splitext(os.path.basename(path))[0])


def image_members(names, task):
    """{part: [paths of its images]} among a zip's (or a folder's) paths.
    An unsplit classify export has them all under "" (they were all trained on)."""
    parts = {}
    for name in names:
        name = name.replace("\\", "/")
        if not is_image(name):
            continue
        if task == "classify":
            match = _CLASSIFY_IMAGE.search(name)
            part = match.group(1) if match else ("" if _CLASSIFY_UNSPLIT.search(name) else None)
        else:
            match = _YOLO_IMAGE.search(name)
            part = match.group(1) if match else None
        if part is not None:
            parts.setdefault(part, []).append(name)
    return parts


def export_parts(path, task):
    """{part: number of images} of an export (only its real parts)."""
    with zipfile.ZipFile(path) as zf:
        members = image_members(zf.namelist(), task)
    return {part: len(members[part]) for part in PARTS if members.get(part)}


def _run_members(task, export_path, run_id):
    """A training's data, as image_members; None when it cannot be read any more."""
    if export_path and os.path.isfile(export_path):
        with zipfile.ZipFile(export_path) as zf:
            return image_members(zf.namelist(), task)
    root = os.path.join(work_dir(run_id), "data") if run_id else ""
    if not root or not os.path.isdir(root):
        return None
    found = [os.path.relpath(os.path.join(folder, f), root) for folder, _, files in os.walk(root) for f in files]
    return image_members(found, task)


def trained_on(task, export_path, run_id=None):
    """The pictures a training learned from (its train part), as seen_key;
    None when that cannot be known any more (export and data both gone)."""
    members = _run_members(task, export_path, run_id)
    if members is None:
        return None
    return {seen_key(p) for p in members.get("train", []) + members.get("", [])}


def selected_on(task, export_path, run_id=None):
    """The pictures of its val part: not learned from, but they chose its
    best epoch and when it stopped. None when that cannot be known."""
    members = _run_members(task, export_path, run_id)
    if members is None:
        return None
    return {seen_key(p) for p in members.get("val", [])}


def count_seen(names, seen):
    """How many of these image paths are in this set of seen_key."""
    return sum(1 for n in names if seen_key(n) in seen)


def _label_of(member):
    return member.replace("/images/", "/labels/").rsplit(".", 1)[0] + ".txt"


def _read_instances(zf, members, task):
    """{member: [class of each object]}. YOLO: class numbers of its label
    file; classify: the picture's class folder."""
    if task == "classify":
        return {m: [m.split("/")[-2]] for m in members}
    known = set(zf.namelist())
    out = {}
    for m in members:
        label = _label_of(m)
        lines = zf.read(label).decode("utf-8", "replace").splitlines() if label in known else []
        out[m] = [int(x.split(" ", 1)[0]) for x in lines if x.strip()]
    return out


def _sources(members, prefixes, runs):
    """Pictures per dataset (their file names start with its name), and for
    which models that dataset is new (none of its pictures were trained on)."""
    counts = {}
    for m in members:
        key = seen_key(m)
        prefix = next((p for p in prefixes if key.startswith(p)), "")
        counts[prefix] = counts.get(prefix, 0) + 1
    out = []
    for prefix, n in sorted(counts.items(), key=lambda kv: -kv[1]):
        new_for = [r["id"] for r in runs if prefix and r["trained"] is not None
                   and not any(k.startswith(prefix) for k in r["trained"])]
        out.append({"name": prefixes.get(prefix, ""), "images": n, "new_for": new_for})
    return out


def composition(per_image, names, prefixes, runs):
    """What the pictures hold: objects per class, pictures without any
    (negatives), and the datasets they come from."""
    classes = {}
    for objects in per_image.values():
        for c in objects:
            row = classes.setdefault(c, {"images": 0, "instances": 0})
            row["instances"] += 1
        for c in set(objects):
            classes[c]["images"] += 1
    # numbers of data.yaml (classes without objects listed too); classify: folder names
    order = list(range(len(names))) + sorted(c for c in classes if c >= len(names)) if names else sorted(classes)
    rows = [{"name": names[c] if names and c < len(names) else str(c),
             **classes.get(c, {"images": 0, "instances": 0})} for c in order]
    return {"images": len(per_image), "instances": sum(len(o) for o in per_image.values()),
            "negatives": sum(1 for o in per_image.values() if not o), "classes": rows,
            "sources": _sources(per_image, prefixes, runs)}


def build_set(task, path, part, runs, exclude, dataset_names=()):
    """The pictures an evaluation uses, fixed before it runs, the same for
    every model chosen with it. ``runs``: [{id, trained, selected}] (sets of
    seen_key, None when unknown). ``exclude``: without what any of them was
    trained on."""
    from geometry.yolo_format import safe_prefix
    with zipfile.ZipFile(path) as zf:
        all_members = image_members(zf.namelist(), task).get(part, [])
        trained = [r["trained"] for r in runs if r["trained"] is not None]
        union = set().union(*trained) if trained else set()
        members = sorted(m for m in all_members if not (exclude and seen_key(m) in union))
        per_image = _read_instances(zf, members, task)
        names = []
        if task != "classify" and "data.yaml" in zf.namelist():
            names = [str(n) for n in _as_list((yaml.safe_load(zf.read("data.yaml")) or {}).get("names"))]
    # longest first: pharmacy_0121_ before pharmacy_
    prefixes = {safe_prefix(n): n for n in sorted(dataset_names, key=len, reverse=True)}
    prefixes.pop("", None)
    digest = hashlib.sha256("\n".join(sorted(seen_key(m) for m in members)).encode("utf-8")).hexdigest()[:16]
    return {
        "members": members, "instances": [len(per_image[m]) for m in members], "part_images": len(all_members),
        "seen": {str(r["id"]): count_seen(all_members, r["trained"] or set()) for r in runs},
        "seen_any": count_seen(all_members, union),
        "seen_known": {str(r["id"]): r["trained"] is not None for r in runs},
        "selection": {str(r["id"]): count_seen(members, r["selected"] or set()) for r in runs},
        "composition": composition(per_image, names, prefixes, runs), "fingerprint": digest,
    }


def unpack_part(path, dest, part, task):
    """Only the chosen part of the export (an export can be many GB).
    Returns its folder."""
    if os.path.isdir(dest):
        shutil.rmtree(dest)
    os.makedirs(dest)
    if task == "classify":
        wanted = re.compile(rf"^([^/]+/{part})/")
    else:
        wanted = re.compile(rf"^((?:.*/)?{part})/(?:images|labels)/")
    folder = None
    with zipfile.ZipFile(path) as zf:
        for member in zf.namelist():
            match = wanted.match(member)
            if not match and member != "data.yaml":
                continue
            target = os.path.realpath(os.path.join(dest, member))
            if not target.startswith(os.path.realpath(dest) + os.sep):
                raise ValueError(f"unsafe path in the export: {member}")
            zf.extract(member, dest)
            if match:
                folder = os.path.join(dest, match.group(1))
    if folder is None:
        raise Refused(f"the export has no {part} images")
    return folder


def _part_images(folder, task):
    """(image path, label path or None) of every picture of an unpacked part."""
    if task == "classify":
        for name in sorted(os.listdir(folder)):
            sub = os.path.join(folder, name)
            if os.path.isdir(sub):
                for f in sorted(os.listdir(sub)):
                    if is_image(f):
                        yield os.path.join(sub, f), None
        return
    images = os.path.join(folder, "images")
    for f in sorted(os.listdir(images)) if os.path.isdir(images) else []:
        if is_image(f):
            yield os.path.join(images, f), os.path.join(folder, "labels", os.path.splitext(f)[0] + ".txt")


def keep_only(folder, task, members):
    """Removes every picture not in the evaluation's list; how many are left."""
    wanted = {os.path.basename(m) for m in members}
    left = 0
    for image, label in list(_part_images(folder, task)):
        if os.path.basename(image) in wanted:
            left += 1
            continue
        os.remove(image)
        if label and os.path.exists(label):
            os.remove(label)
    return left


def _name(value):
    return str(value).strip().lower()


def _as_list(names):
    """Ultralytics' names: a list, or {index: name}."""
    if isinstance(names, dict):
        return [names[k] for k in sorted(names, key=int)]
    return list(names or [])


def align_classes(model_names, data_names):
    """{data class index: model class index}, and the data's classes the
    model does not know. Predictions and labels are compared by number, so
    the same class must have the same number."""
    known = {_name(n): i for i, n in enumerate(model_names)}
    mapping, unknown = {}, []
    for i, n in enumerate(data_names):
        if _name(n) in known:
            mapping[i] = known[_name(n)]
        else:
            unknown.append(str(n))
    return mapping, unknown


def remap_labels(labels_dir, mapping):
    """Renumbers the class (first column) of every label file."""
    for f in os.listdir(labels_dir) if os.path.isdir(labels_dir) else []:
        path = os.path.join(labels_dir, f)
        lines = []
        with open(path, encoding="utf-8") as fp:
            for line in fp:
                head, _, rest = line.strip().partition(" ")
                if head:
                    lines.append(f"{mapping[int(head)]} {rest}".rstrip())
        with open(path, "w", encoding="utf-8") as fp:
            fp.write("\n".join(lines) + ("\n" if lines else ""))


def prepare_yolo(root, folder, model_names, model_kpt_shape):
    """The dataset file for this one part, the classes numbered as the
    model's. Returns (its path, notes for the page)."""
    with open(os.path.join(root, "data.yaml"), encoding="utf-8") as fp:
        data = yaml.safe_load(fp) or {}
    data_names = _as_list(data.get("names"))
    mapping, unknown = align_classes(model_names, data_names)
    if unknown:
        raise Refused("the model does not know these classes of the data: " + ", ".join(unknown[:20]))
    shape = data.get("kpt_shape")
    if (shape or model_kpt_shape) and list(shape or []) != list(model_kpt_shape or []):
        raise Refused(f"keypoints differ: the model has {model_kpt_shape}, the data {shape}")
    if any(k != v for k, v in mapping.items()):
        remap_labels(os.path.join(folder, "labels"), mapping)
    images = os.path.relpath(os.path.join(folder, "images"), root)
    data.update(train=images, val=images, names=list(model_names), nc=len(model_names))
    data.pop("test", None)
    target = os.path.join(root, "eval.yaml")
    with open(target, "w", encoding="utf-8") as fp:
        yaml.safe_dump(data, fp, allow_unicode=True, sort_keys=False)
    used = {_name(n) for n in data_names}
    return target, {"renumbered": any(k != v for k, v in mapping.items()),
                    "not_in_data": [str(n) for n in model_names if _name(n) not in used]}


def prepare_classify(folder, model_names):
    """Ultralytics numbers classify classes by sorted folder name: the
    folders must be the model's classes. Returns (dataset folder, notes)."""
    classes = sorted(d for d in os.listdir(folder) if os.path.isdir(os.path.join(folder, d)))
    if classes != [str(n) for n in model_names]:
        raise Refused("classification needs the same classes as the model: "
                      f"it has {', '.join(map(str, model_names))}; the data has {', '.join(classes)}")
    root = os.path.dirname(folder)
    if os.path.basename(folder) != "val":
        os.rename(folder, os.path.join(root, "val"))
    # Ultralytics insists on a train folder
    os.symlink("val", os.path.join(root, "train"))
    return root, {"renumbered": False, "not_in_data": []}


def clean_numbers(value):
    """Plain JSON (numpy numbers as numbers; NaN, which a browser cannot read, as null)."""
    if isinstance(value, dict):
        return {str(k): clean_numbers(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean_numbers(v) for v in value]
    if hasattr(value, "item"):
        value = value.item()
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def validate(config):
    """The child process: Ultralytics' validation, the results as JSON."""
    from ultralytics import YOLO
    model = YOLO(config["model"])
    task = config["task"]
    if model.task != task:
        raise Refused(f"the model is a {model.task} model; the data is {task}")
    names = _as_list(model.names)
    net = model.model
    kpt_shape = getattr(net, "kpt_shape", None) or (getattr(net, "yaml", None) or {}).get("kpt_shape")
    if task == "classify":
        data, notes = prepare_classify(config["folder"], names)
    else:
        data, notes = prepare_yolo(config["root"], config["folder"], names, kpt_shape)
    args = dict(data=data, split="val", imgsz=config["imgsz"], batch=config["batch"], plots=True,
                project=config["out"], name="val", exist_ok=True)
    if config.get("device"):
        args["device"] = config["device"]
    metrics = model.val(**args)
    return {"metrics": clean_numbers(dict(metrics.results_dict)), "speed": clean_numbers(dict(metrics.speed)),
            "per_class": clean_numbers(metrics.summary()), "notes": notes}


def main(path):
    with open(path, encoding="utf-8") as fp:
        config = json.load(fp)
    target = os.path.join(config["out"], RESULT)
    try:
        result = validate(config)
    except Refused as e:
        with open(target, "w", encoding="utf-8") as fp:
            json.dump({"error": str(e)}, fp)
        print(f"Cannot evaluate: {e}", flush=True)
        return EXIT_REFUSED
    with open(target, "w", encoding="utf-8") as fp:
        json.dump(result, fp)
    return 0


# ----- the trainer's side -----


def _now():
    return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)


def claim_eval():
    """The oldest queued evaluation, now running here; None when there is none."""
    db = _db()
    for first in db.EvalRunModel.objects(status="queued").order_by("id").only("id")[:5]:
        if db.EvalRunModel.objects(id=first.id, status="queued").update_one(
                set__status="running", set__started_at=_now(), set__worker=trainer_name()):
            return db.EvalRunModel.objects(id=first.id).first()
    return None


def recover_evals():
    """Evaluations left "running" when the trainer stopped. The images they
    had unpacked go (an evaluation always starts from the export again), also
    of those ended from the page while the trainer was off."""
    root = os.path.join(models_dir(), ".training")
    for name in os.listdir(root) if os.path.isdir(root) else []:
        number, data = name[len("eval-"):], os.path.join(root, name, "data")
        if not name.startswith("eval-") or not number.isdigit() or not os.path.isdir(data):
            continue
        ev = _db().EvalRunModel.objects(id=int(number)).only("status").first()
        if ev is not None and ev.status != "queued":
            shutil.rmtree(data, ignore_errors=True)
            logger.info("evaluation %s was cut off: its unpacked images are removed", number)
    _db().EvalRunModel.objects(status="running").update(
        set__status="failed", set__error="the trainer restarted during this evaluation", set__ended_at=_now())


def build_command(config_path):
    """The child's command line (replaced in tests)."""
    return [sys.executable, "-m", "trainer.evaluate", config_path]


def _prepare(ev, work):
    """Unpacks the part and leaves only the evaluation's pictures; its config."""
    db = _db()
    export = db.ExportModel.objects(id=ev.export_id).first()
    if export is None or not export.path or not os.path.isfile(export.path):
        raise Refused("the export file no longer exists")
    use_last = (ev.params or {}).get("weights") == "last"
    model = os.path.join(models_dir(), ev.model_name or "")
    if not use_last and (not ev.model_name or not os.path.isfile(model)):
        raise Refused("the trained model file no longer exists")
    root = os.path.join(work, "data")
    folder = unpack_part(export.path, root, ev.split, ev.task)
    if use_last:
        model = last_model(ev.run_id, root)  # in the unpacked folder: removed with it
    image_set = db.EvalSetModel.objects(id=ev.set_id).first() if ev.set_id else None
    if image_set is not None:
        left = keep_only(folder, ev.task, image_set.members)
        if left != len(image_set.members):
            raise Refused(f"the export changed: {left} of the {len(image_set.members)} chosen images are in it")
    return {"model": model, "task": ev.task, "root": root, "folder": folder, "out": work,
            "imgsz": int(ev.params.get("imgsz") or 640), "batch": int(ev.params.get("batch") or 16)}


def _gone(ev, work):
    """Its record was removed meanwhile: nothing of it is kept."""
    if patiently(lambda: _db().EvalRunModel.objects(id=ev.id).only("id").first()) is not None:
        return False
    shutil.rmtree(work, ignore_errors=True)
    return True


def execute_eval(ev, command=None):
    """One evaluation, to its end (or until stopped, or removed). However
    this ends, its program has ended too."""
    with beating():
        _execute_eval(ev, command)


def _execute_eval(ev, command):
    work = eval_dir(ev.id)
    data = os.path.join(work, "data")
    try:
        shutil.rmtree(work, ignore_errors=True)
        os.makedirs(work)
        ev.update(set__log_tail=f"Unpacking the {ev.split} images of export #{ev.export_id}…")
        config = _prepare(ev, work)
        config_path = os.path.join(work, "config.json")
        with open(config_path, "w", encoding="utf-8") as fp:
            json.dump(config, fp)
        cmd = (command or build_command)(config_path)
    except Exception as e:  # nothing started: say why
        logger.warning("evaluation %s: %s", ev.id, e)
        shutil.rmtree(data, ignore_errors=True)
        error = str(e)[:1000]
        patiently(lambda: ev.update(set__status="failed", set__error=error, set__ended_at=_now()))
        _gone(ev, work)
        return
    if _gone(ev, work):  # while its images were unpacked: it does not start
        return
    env = dict(os.environ, PYTHONUNBUFFERED="1",
               PYTHONPATH=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    code, stopped, tail = None, False, ""
    try:
        with open(os.path.join(work, "eval.log"), "ab") as log:
            out = LogFollower(log)
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=work, env=env,
                                    start_new_session=True)
            reader = threading.Thread(target=out.follow, args=(proc.stdout,), daemon=True)
            try:
                reader.start()
                shown = -1
                while True:
                    code = proc.poll()
                    shown, stop = _report(ev, out, shown)
                    if code is not None:
                        break
                    if stop and not stopped:
                        stopped = True
                        interrupt(proc)
                    time.sleep(1)
            finally:
                end_program(proc)
                reader.join(timeout=10)
                proc.stdout.close()
            tail = out.tail()
    finally:
        # gigabytes of images, not needed any more
        shutil.rmtree(data, ignore_errors=True)
    if not _gone(ev, work):
        _finish(ev, work, code, stopped, tail)
        _gone(ev, work)


def _report(ev, out, shown):
    """The output so far, to the page. Returns (which state of the output it
    has, whether to stop: asked for, or the record is gone). Without the
    database the evaluation goes on and tells it later."""
    try:
        ev.reload("stop_requested")
        version = out.version
        if version != shown:
            ev.update(set__log_tail=out.tail())
        heartbeat()  # no heartbeat: the page says the trainer is off
        return version, bool(ev.stop_requested)
    except _db().EvalRunModel.DoesNotExist:
        logger.warning("evaluation %s was removed: ending it", ev.id)
        return shown, True
    except database_errors() as e:
        logger.warning("evaluation %s: the database is away (%s), it goes on", ev.id, e)
        return shown, False


def _finish(ev, work, code, stopped, tail):
    result = {}
    try:
        with open(os.path.join(work, RESULT), encoding="utf-8") as fp:
            result = json.load(fp)
    except (OSError, ValueError):
        pass
    if stopped:
        status, error = "stopped", ""
    elif code == 0 and result.get("metrics") is not None:
        status, error = "done", ""
    else:
        lines = tail.strip().splitlines()
        status, error = "failed", (result.get("error") or (lines[-1] if lines else f"exit code {code}"))[:1000]
    patiently(lambda: ev.update(
        set__status=status, set__error=error, set__log_tail=tail, set__ended_at=_now(),
        set__metrics=result.get("metrics") or {}, set__speed=result.get("speed") or {},
        set__per_class=result.get("per_class") or [], set__notes=result.get("notes") or {}))


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1]))
    except Exception:  # its last line is what the page shows
        traceback.print_exc()
        sys.exit(1)
