"""A finished training, measured on another export: Ultralytics' validation
of its best weights on one part (train / val / test) of a YOLO export, run by
this server's trainer between trainings (it uses the same GPU).

    python -m trainer.evaluate <config.json>     (the child process)

A new split of the same pictures mostly holds pictures the model was trained
on, which makes the numbers look better than they are: they are counted by
file name (exports name them the same way), and can be left out.
"""
import datetime
import json
import logging
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import traceback
import zipfile

import yaml

from .runner import LogFollower, _db, archive_path, heartbeat, last_weights, models_dir, trainer_name, work_dir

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


def trained_on(task, export_path, run_id=None):
    """The pictures a training learned from (its train part), as seen_key;
    None when that cannot be known any more (export and data both gone)."""
    if export_path and os.path.isfile(export_path):
        with zipfile.ZipFile(export_path) as zf:
            members = image_members(zf.namelist(), task)
    else:
        root = os.path.join(work_dir(run_id), "data") if run_id else ""
        if not root or not os.path.isdir(root):
            return None
        found = [os.path.relpath(os.path.join(folder, f), root) for folder, _, files in os.walk(root) for f in files]
        members = image_members(found, task)
    return {seen_key(p) for p in members.get("train", []) + members.get("", [])}


def count_seen(names, seen):
    """How many of these image paths the model was trained on."""
    return sum(1 for n in names if seen_key(n) in seen)


def overlap(task, path, part, trained):
    """{images, seen, known} of one part of an export."""
    with zipfile.ZipFile(path) as zf:
        names = image_members(zf.namelist(), task).get(part, [])
    return {"images": len(names), "seen": count_seen(names, trained) if trained is not None else 0,
            "known": trained is not None}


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


def drop_seen(folder, task, seen):
    """Removes the pictures the model was trained on; how many are left."""
    left = 0
    for image, label in list(_part_images(folder, task)):
        if seen_key(image) not in seen:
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
    """Evaluations left "running" when the trainer stopped."""
    _db().EvalRunModel.objects(status="running").update(
        set__status="failed", set__error="the trainer restarted during this evaluation", set__ended_at=_now())


def build_command(config_path):
    """The child's command line (replaced in tests)."""
    return [sys.executable, "-m", "trainer.evaluate", config_path]


def _prepare(ev, work):
    """Unpacks the part and leaves out what was asked; (config, what it counted)."""
    db = _db()
    export = db.ExportModel.objects(id=ev.export_id).first()
    if export is None or not export.path or not os.path.isfile(export.path):
        raise Refused("the export file no longer exists")
    use_last = (ev.params or {}).get("weights") == "last"
    model = os.path.join(models_dir(), ev.model_name or "")
    if not use_last and (not ev.model_name or not os.path.isfile(model)):
        raise Refused("the trained model file no longer exists")
    run = db.TrainRunModel.objects(id=ev.run_id).first()
    run_export = db.ExportModel.objects(id=run.export_id).first() if run else None
    trained = trained_on(ev.task, run_export.path if run_export else None, ev.run_id)
    root = os.path.join(work, "data")
    folder = unpack_part(export.path, root, ev.split, ev.task)
    if use_last:
        model = last_model(ev.run_id, root)  # in the unpacked folder: removed with it
    names = [image for image, _ in _part_images(folder, ev.task)]
    counted = {"images": len(names), "seen_images": count_seen(names, trained or set()),
               "seen_known": trained is not None, "evaluated_images": len(names)}
    if (ev.params or {}).get("exclude_seen") and trained:
        counted["evaluated_images"] = drop_seen(folder, ev.task, trained)
        if not counted["evaluated_images"]:
            raise Refused("every image of this part was used to train the model: nothing is left")
    config = {"model": model, "task": ev.task, "root": root, "folder": folder, "out": work,
              "imgsz": int(ev.params.get("imgsz") or 640), "batch": int(ev.params.get("batch") or 16)}
    return config, counted


def execute_eval(ev, command=None):
    """One evaluation, to its end (or until stopped)."""
    work = eval_dir(ev.id)
    data = os.path.join(work, "data")
    try:
        shutil.rmtree(work, ignore_errors=True)
        os.makedirs(work)
        ev.update(set__log_tail=f"Unpacking the {ev.split} images of export #{ev.export_id}…")
        config, counted = _prepare(ev, work)
        ev.update(**{f"set__{k}": v for k, v in counted.items()})
        config_path = os.path.join(work, "config.json")
        with open(config_path, "w", encoding="utf-8") as fp:
            json.dump(config, fp)
        cmd = (command or build_command)(config_path)
    except Exception as e:  # nothing started: say why
        logger.warning("evaluation %s: %s", ev.id, e)
        ev.update(set__status="failed", set__error=str(e)[:1000], set__ended_at=_now())
        shutil.rmtree(data, ignore_errors=True)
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
            reader.start()
            shown = -1
            while True:
                code = proc.poll()
                ev.reload("stop_requested")
                if out.version != shown:
                    shown = out.version
                    ev.update(set__log_tail=out.tail())
                heartbeat()  # no heartbeat: the page says the trainer is off
                if code is not None:
                    break
                if ev.stop_requested and not stopped:
                    stopped = True
                    os.killpg(proc.pid, signal.SIGINT)
                    try:
                        proc.wait(timeout=30)
                    except subprocess.TimeoutExpired:
                        os.killpg(proc.pid, signal.SIGKILL)
                time.sleep(1)
            reader.join(timeout=10)
            proc.stdout.close()
            tail = out.tail()
    finally:
        # gigabytes of images, not needed any more
        shutil.rmtree(data, ignore_errors=True)
    _finish(ev, work, code, stopped, tail)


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
    ev.update(set__status=status, set__error=error, set__log_tail=tail, set__ended_at=_now(),
              set__metrics=result.get("metrics") or {}, set__speed=result.get("speed") or {},
              set__per_class=result.get("per_class") or [], set__notes=result.get("notes") or {})


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1]))
    except Exception:  # its last line is what the page shows
        traceback.print_exc()
        sys.exit(1)
