"""A finished training measured on another export: which pictures it has
seen, classes aligned by name, and the job with a stand-in for Ultralytics."""
import json
import os
import sys
import uuid
import zipfile

import pytest
import yaml

from webserver.util.passwords import hash_password
from trainer import evaluate as E

YAML = "train: d/train/images\nval: d/val/images\nnames:\n  0: 'a'\n  1: 'b'\n"

FAKE = r'''
import json, os, sys, time
cfg = json.load(open(sys.argv[1]))
if os.environ.get("FAKE_EVAL") == "refuse":
    json.dump({"error": "the model does not know these classes of the data: c"}, open(os.path.join(cfg["out"], "result.json"), "w"))
    sys.exit(3)
if os.environ.get("FAKE_EVAL") == "slow":
    time.sleep(30)
names = sorted(os.listdir(os.path.join(cfg["folder"], "images")))
print("images:", names, flush=True)
print("weights:", open(cfg["model"]).read(), flush=True)
os.makedirs(os.path.join(cfg["out"], "val"))
open(os.path.join(cfg["out"], "val", "BoxPR_curve.png"), "wb").write(b"png")
open(os.path.join(cfg["out"], "val", "notes.txt"), "w").write("not a plot")
json.dump({"metrics": {"metrics/mAP50(B)": 0.5}, "speed": {"inference": 3.0},
           "per_class": [{"Class": "a", "Instances": len(names), "mAP50": 0.5}],
           "notes": {"renumbered": False, "not_in_data": []}}, open(os.path.join(cfg["out"], "result.json"), "w"))
'''


def _zip(path, parts, data=YAML):
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("data.yaml", data)
        for part, names in parts.items():
            for n in names:
                zf.writestr(f"d/{part}/images/{n}.jpg", b"x")
                zf.writestr(f"d/{part}/labels/{n}.txt", "0 0.5 0.5 0.1 0.1\n1 0.2 0.2 0.1 0.1\n")
    return str(path)


def test_image_members_of_each_layout():
    names = ["data.yaml", "d/train/images/a.jpg", "d/train/labels/a.txt", "d/val/images/b.PNG", "train/images/c.jpg"]
    assert E.image_members(names, "detect") == {"train": ["d/train/images/a.jpg", "train/images/c.jpg"],
                                                "val": ["d/val/images/b.PNG"]}
    assert E.image_members(["d/train/cat/a.jpg", "d/test/dog/b.jpg", "classes.txt"], "classify") == {
        "train": ["d/train/cat/a.jpg"], "test": ["d/test/dog/b.jpg"]}
    # not split: all under "", a class called "train" is still a class
    assert E.image_members(["d/train/a.jpg"], "classify") == {"": ["d/train/a.jpg"]}


def test_a_pictures_augmented_versions_are_that_picture():
    assert E.seen_key("d/val/images/ds_0001_aug2.jpg") == E.seen_key("d/train/images/ds_0001.png") == "ds_0001"
    assert E.seen_key("ds_aug.jpg") == "ds_aug"


def _r(id, trained, selected=frozenset()):
    return {"id": id, "trained": trained, "selected": set(selected)}


def test_what_was_trained_on_is_counted(tmp_path):
    old = _zip(tmp_path / "old.zip", {"train": ["x", "y"], "val": ["held_out"]})
    new = _zip(tmp_path / "new.zip", {"train": ["z"], "val": ["x", "held_out", "w"]})
    trained = E.trained_on("detect", old)
    # the old export's val pictures were not trained on: they chose the best epoch
    assert trained == {"x", "y"} and E.selected_on("detect", old) == {"held_out"}
    built = E.build_set("detect", new, "val", [_r(1, trained, {"held_out"})], False)
    assert (built["part_images"], built["seen"], built["seen_known"]) == (3, {"1": 1}, {"1": True})
    assert len(built["members"]) == 3 and built["selection"] == {"1": 1}
    unknown = E.build_set("detect", new, "val", [_r(1, None)], False)
    assert unknown["seen"] == {"1": 0} and unknown["seen_known"] == {"1": False}
    assert E.trained_on("detect", str(tmp_path / "gone.zip"), None) is None


def test_the_common_set_leaves_out_what_any_model_trained_on(tmp_path):
    new = _zip(tmp_path / "new.zip", {"val": ["a", "b", "c", "d"]})
    built = E.build_set("detect", new, "val", [_r(1, {"a"}), _r(2, {"b"})], True)
    assert [os.path.basename(m) for m in built["members"]] == ["c.jpg", "d.jpg"]
    assert built["seen"] == {"1": 1, "2": 1} and built["seen_any"] == 2
    # the same pictures have the same fingerprint, others do not
    again = E.build_set("detect", new, "val", [_r(9, {"a", "b"})], True)
    assert again["fingerprint"] == built["fingerprint"]
    assert E.build_set("detect", new, "val", [_r(1, {"a"})], True)["fingerprint"] != built["fingerprint"]


def test_composition(tmp_path):
    path = str(tmp_path / "c.zip")
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("data.yaml", "names:\n  0: 'a'\n  1: 'b'\n  2: 'never'\n")
        for name, label in (("ds1_p", "0 .5 .5 .1 .1\n0 .2 .2 .1 .1\n1 .3 .3 .1 .1\n"), ("ds2_q", "0 .5 .5 .1 .1\n"), ("ds2_empty", "")):
            zf.writestr(f"d/val/images/{name}.jpg", b"x")
            zf.writestr(f"d/val/labels/{name}.txt", label)
        zf.writestr("d/val/images/ds2_nolabel.jpg", b"x")
    built = E.build_set("detect", path, "val", [_r(7, {"ds1_old"})], False, ["ds1", "ds2"])
    c = built["composition"]
    assert (c["images"], c["instances"], c["negatives"]) == (4, 4, 2)
    assert c["classes"] == [{"name": "a", "images": 2, "instances": 3}, {"name": "b", "images": 1, "instances": 1},
                            {"name": "never", "images": 0, "instances": 0}]
    assert c["sources"] == [{"name": "ds2", "images": 3, "new_for": [7]}, {"name": "ds1", "images": 1, "new_for": []}]
    assert sorted(built["instances"]) == [0, 0, 1, 3]


def test_a_longer_dataset_name_wins(tmp_path):
    path = _zip(tmp_path / "e.zip", {"val": ["pharmacy_0121_1"]})
    assert E.build_set("detect", path, "val", [], False, ["pharmacy", "pharmacy_0121"])["composition"]["sources"][0]["name"] == "pharmacy_0121"


def test_only_the_chosen_part_is_unpacked(tmp_path):
    path = _zip(tmp_path / "e.zip", {"train": ["a"], "val": ["b"]})
    folder = E.unpack_part(path, str(tmp_path / "out"), "val", "detect")
    assert folder.endswith("d/val") and os.path.isfile(os.path.join(folder, "images", "b.jpg"))
    assert not os.path.exists(tmp_path / "out" / "d" / "train")
    with pytest.raises(E.Refused):
        E.unpack_part(path, str(tmp_path / "out"), "test", "detect")


def test_keep_only_removes_image_and_label(tmp_path):
    folder = E.unpack_part(_zip(tmp_path / "e.zip", {"val": ["x", "w"]}), str(tmp_path / "o"), "val", "detect")
    assert E.keep_only(folder, "detect", ["d/val/images/w.jpg"]) == 1
    assert os.listdir(os.path.join(folder, "images")) == ["w.jpg"]
    assert os.listdir(os.path.join(folder, "labels")) == ["w.txt"]


def _prepared(tmp_path, model_names, kpt=None, data=YAML):
    root = str(tmp_path / "o")
    folder = E.unpack_part(_zip(tmp_path / "e.zip", {"val": ["x"]}, data), root, "val", "detect")
    path, notes = E.prepare_yolo(root, folder, model_names, kpt)
    return yaml.safe_load(open(path)), open(os.path.join(folder, "labels", "x.txt")).read().split("\n"), notes


def test_same_classes_are_left_as_they_are(tmp_path):
    data, labels, notes = _prepared(tmp_path, ["a", "b"])
    assert labels[:2] == ["0 0.5 0.5 0.1 0.1", "1 0.2 0.2 0.1 0.1"]
    assert notes == {"renumbered": False, "not_in_data": []}
    assert data["val"] == data["train"] == "d/val/images" and data["names"] == ["a", "b"]


def test_classes_in_another_order_get_the_models_numbers(tmp_path):
    data, labels, notes = _prepared(tmp_path, ["c", "B", "a"])
    # "a" was 0 and is the model's 2; "b" was 1 and is its 1 ("B": case ignored)
    assert labels[:2] == ["2 0.5 0.5 0.1 0.1", "1 0.2 0.2 0.1 0.1"]
    assert notes == {"renumbered": True, "not_in_data": ["c"]}
    assert data["names"] == ["c", "B", "a"] and data["nc"] == 3


def test_a_class_the_model_does_not_know_is_refused(tmp_path):
    with pytest.raises(E.Refused, match="b"):
        _prepared(tmp_path, ["a"])


def test_other_keypoints_are_refused(tmp_path):
    with pytest.raises(E.Refused, match="keypoints"):
        _prepared(tmp_path, ["a", "b"], [33, 3], YAML + "kpt_shape: [17, 3]\n")
    assert _prepared(tmp_path, ["a", "b"], [17, 3], YAML + "kpt_shape: [17, 3]\n")[2]["renumbered"] is False


def test_nan_becomes_null():
    assert E.clean_numbers({"a": float("nan"), "b": [1.5]}) == {"a": None, "b": [1.5]}


def _login(username, role=None):
    from database import UserModel
    from webserver import app
    UserModel.objects(username=username).delete()
    UserModel(username=username, password=hash_password("pw"), name=username, is_admin=False,
              role=role or "user").save()
    c = app.test_client()
    assert c.post("/api/user/login", json={"username": username, "password": "pw"}).status_code == 200
    return c


@pytest.fixture
def setup(dataset_directory, tmp_path, monkeypatch):
    from database import EvalRunModel, ExportModel, RoleModel, TrainRunModel
    from config import Config
    from trainer import runner
    models = tmp_path / "models"
    (models / "trained").mkdir(parents=True)
    (models / "trained" / "m.pt").write_bytes(b"best-file")
    monkeypatch.setenv("MODELS_DIRECTORY", str(models))
    monkeypatch.setattr(Config, "MODELS_DIRECTORY", str(models))
    RoleModel.objects(key="ev_trainer").delete()
    RoleModel(key="ev_trainer", name="ev_trainer", permissions=["train"]).save()
    EvalRunModel.objects.delete()
    owner = _login("ev_owner", role="ev_trainer")
    name = f"ev_ds_{uuid.uuid4().hex[:8]}"  # a removed dataset keeps its name in the trash
    made = owner.post("/api/dataset/", json={"name": name})
    assert made.status_code == 200, made.data
    ds = made.get_json()["id"]
    tags = ["YOLO", "detect", "a", "b"]
    old = ExportModel(dataset_id=ds, tags=tags, path=_zip(tmp_path / "old.zip", {"train": ["x", "y"], "val": ["v"]}))
    old.save()
    new = ExportModel(dataset_id=ds, tags=tags,
                      path=_zip(tmp_path / "new.zip", {"train": ["z"], "val": ["x", "w"]}))
    new.save()
    obb = ExportModel(dataset_id=ds, tags=["YOLO", "obb", "a"], path=_zip(tmp_path / "obb.zip", {"val": ["q"]}))
    obb.save()
    run = TrainRunModel(name="r1", creator="ev_owner", export_id=old.id, dataset_id=ds, dataset_names=["ev_ds"],
                        task="detect", status="done", model_name="trained/m.pt", params={"imgsz": 1280, "label": "y.pt"},
                        metrics=[{"epoch": 1, "metrics/mAP50(B)": 0.9, "metrics/mAP50-95(B)": 0.8},
                                 {"epoch": 2, "metrics/mAP50(B)": 0.2, "metrics/mAP50-95(B)": 0.1}])
    run.save()
    runner.heartbeat("CPU", {"version": "1"}, name=runner.trainer_name(), kind="local", run_id=None)
    script = tmp_path / "fake.py"
    script.write_text(FAKE)
    yield {"c": owner, "ds": ds, "old": old, "new": new, "obb": obb, "run": run,
           "command": lambda config: [sys.executable, str(script), config]}
    for e in (old, new, obb):
        e.delete()
    run.delete()
    EvalRunModel.objects.delete()
    owner.delete(f"/api/dataset/{ds}")


def _start(s, **extra):
    r = s["c"].post("/api/evaluate/", json={"run_ids": [s["run"].id], "export_id": s["new"].id, "split": "val", **extra})
    assert r.status_code == 200, r.data
    return r.get_json()["evaluations"][0]


def test_options_and_preview(setup):
    c, new = setup["c"], setup["new"]
    body = c.get("/api/evaluate/options").get_json()
    assert [r["id"] for r in body["runs"]] == [setup["run"].id] and body["runs"][0]["imgsz"] == 1280
    row = next(e for e in body["exports"] if e["id"] == new.id)
    assert row["parts"] == {"train": 1, "val": 2}
    assert body["trainer"] == {"alive": True, "training": False}
    r = c.post("/api/evaluate/preview", json={"run_ids": [setup["run"].id], "export_id": new.id, "split": "val"})
    body = r.get_json()
    assert (body["images"], body["evaluated"], body["seen"], body["known"]) == (2, 2, 1, True)
    assert body["per_run"][0]["seen"] == 1 and body["composition"]["images"] == 2


def test_bad_choices(setup):
    from database import TrainRunModel
    c, run = setup["c"], setup["run"]
    post = lambda **kw: c.post("/api/evaluate/", json={"run_ids": [run.id], "export_id": setup["new"].id, "split": "val", **kw})
    assert post(split="test").status_code == 400          # no such part in it
    assert post(split="../x").status_code == 400
    assert post(export_id=setup["obb"].id).status_code == 400  # another task
    TrainRunModel.objects(id=run.id).update(set__status="running")
    assert post().status_code == 400                      # not finished
    TrainRunModel.objects(id=run.id).update(set__status="done", set__model_name="trained/gone.pt")
    assert post().status_code == 400                      # its model is gone
    TrainRunModel.objects(id=run.id).update(set__model_name="trained/m.pt")


def test_permissions(setup):
    plain = _login("ev_plain")
    other = _login("ev_other", role="ev_trainer")
    created = _start(setup)
    assert plain.get("/api/evaluate/options").status_code == 403
    assert plain.get("/api/evaluate/").status_code == 403
    # may train, but none of this data is theirs
    assert other.get("/api/evaluate/options").get_json()["runs"] == []
    assert other.get("/api/evaluate/").get_json()["evaluations"] == []
    assert other.get(f"/api/evaluate/{created['id']}").status_code == 400
    assert other.post("/api/evaluate/", json={"run_ids": [setup["run"].id], "export_id": setup["new"].id}).status_code == 400


def test_the_whole_evaluation(setup):
    from database import EvalRunModel
    c = setup["c"]
    created = _start(setup)
    assert created["status"] == "queued" and created["params"] == {"weights": "best", "imgsz": 1280, "batch": 16, "exclude_seen": False, "common_with": []}
    assert created["train_best"]["metrics"]["metrics/mAP50(B)"] == 0.9
    ev = E.claim_eval()
    assert ev.id == created["id"] and E.claim_eval() is None
    E.execute_eval(ev, setup["command"])
    body = c.get(f"/api/evaluate/{ev.id}").get_json()
    assert body["status"] == "done", body
    assert body["metrics"] == {"metrics/mAP50(B)": 0.5}
    assert (body["images"], body["seen_images"], body["evaluated_images"], body["seen_known"]) == (2, 1, 2, True)
    assert "x.jpg" in body["log_tail"] and "w.jpg" in body["log_tail"]
    # the unpacked images are gone, the plots stay (and only they are served)
    assert not os.path.exists(os.path.join(E.eval_dir(ev.id), "data"))
    assert body["plots"] == ["BoxPR_curve.png"]
    assert c.get(f"/api/evaluate/{ev.id}/files/BoxPR_curve.png").status_code == 200
    for bad in ("notes.txt", "..%2Fconfig.json", "result.json"):
        assert c.get(f"/api/evaluate/{ev.id}/files/{bad}").status_code == 404
    assert c.delete(f"/api/evaluate/{ev.id}").status_code == 200
    assert not os.path.exists(E.eval_dir(ev.id)) and EvalRunModel.objects(id=ev.id).first() is None


def _write_last(run_id):
    from trainer import runner
    os.makedirs(os.path.dirname(runner.last_weights(run_id)))
    with open(runner.last_weights(run_id), "w") as fp:
        fp.write("last-file")


def test_best_is_the_default_and_only_choice_without_a_last(setup):
    c = setup["c"]
    assert c.get("/api/evaluate/options").get_json()["runs"][0]["weights"] == ["best"]
    r = c.post("/api/evaluate/", json={"run_ids": [setup["run"].id], "export_id": setup["new"].id, "weights": "last"})
    assert r.status_code == 400
    r = c.post("/api/evaluate/", json={"run_ids": [setup["run"].id], "export_id": setup["new"].id, "weights": "x.pt"})
    assert r.status_code == 400
    created = _start(setup)
    E.execute_eval(E.claim_eval(), setup["command"])
    assert "weights: best-file" in c.get(f"/api/evaluate/{created['id']}").get_json()["log_tail"]


def test_last_is_evaluated_and_compared_with_the_last_epoch(setup):
    c = setup["c"]
    _write_last(setup["run"].id)
    row = c.get("/api/evaluate/options").get_json()["runs"][0]
    assert row["weights"] == ["best", "last"] and row["best"]["epoch"] == 1 and row["last_epoch"] == 2
    created = _start(setup, weights="last")
    assert created["params"]["weights"] == "last"
    assert created["train_best"] == {"epoch": 2, "metrics": {"metrics/mAP50(B)": 0.2, "metrics/mAP50-95(B)": 0.1}}
    E.execute_eval(E.claim_eval(), setup["command"])
    body = c.get(f"/api/evaluate/{created['id']}").get_json()
    assert body["status"] == "done" and "weights: last-file" in body["log_tail"]
    # the best one is still compared with its own epoch
    assert _start(setup)["train_best"]["epoch"] == 1


def test_last_of_a_remote_training_comes_out_of_its_results_zip(setup):
    from trainer import runner
    c, run_id = setup["c"], setup["run"].id
    os.makedirs(runner.work_dir(run_id))
    with zipfile.ZipFile(runner.archive_path(run_id), "w") as zf:
        zf.writestr("top/weights/best.pt", "not this one")
        zf.writestr("top/weights/last.pt", "last-in-zip")
    assert c.get("/api/evaluate/options").get_json()["runs"][0]["weights"] == ["best", "last"]
    created = _start(setup, weights="last")
    ev = E.claim_eval()
    E.execute_eval(ev, setup["command"])
    body = c.get(f"/api/evaluate/{created['id']}").get_json()
    assert body["status"] == "done" and "weights: last-in-zip" in body["log_tail"]
    assert not os.path.exists(os.path.join(E.eval_dir(ev.id), "data"))  # the copy goes with the data


def test_a_run_whose_model_was_removed_can_still_use_last(setup):
    from database import TrainRunModel
    TrainRunModel.objects(id=setup["run"].id).update(set__model_name="trained/gone.pt")
    _write_last(setup["run"].id)
    assert setup["c"].get("/api/evaluate/options").get_json()["runs"][0]["weights"] == ["last"]
    assert _start(setup, weights="last")["status"] == "queued"
    TrainRunModel.objects(id=setup["run"].id).update(set__model_name="trained/m.pt")


def test_exclude_seen_evaluates_only_the_unseen(setup):
    c = setup["c"]
    created = _start(setup, exclude_seen=True)
    ev = E.claim_eval()
    E.execute_eval(ev, setup["command"])
    body = c.get(f"/api/evaluate/{created['id']}").get_json()
    assert (body["images"], body["seen_images"], body["evaluated_images"]) == (2, 1, 1)
    assert "w.jpg" in body["log_tail"] and "x.jpg" not in body["log_tail"]


def test_nothing_left_after_excluding(setup, tmp_path):
    from database import ExportModel
    only = ExportModel(dataset_id=setup["ds"], tags=["YOLO", "detect", "a", "b"],
                       path=_zip(tmp_path / "seen.zip", {"val": ["x", "y"]}))
    only.save()
    try:
        r = setup["c"].post("/api/evaluate/", json={"run_ids": [setup["run"].id], "export_id": only.id, "split": "val", "exclude_seen": True})
        assert r.status_code == 400 and "nothing is left" in r.get_json()["message"]
    finally:
        only.delete()


def _second_run(setup, tmp_path, names):
    from database import ExportModel, TrainRunModel
    own = ExportModel(dataset_id=setup["ds"], tags=["YOLO", "detect", "a", "b"],
                      path=_zip(tmp_path / "second.zip", names))
    own.save()
    run = TrainRunModel(name="r2", creator="ev_owner", export_id=own.id, dataset_id=setup["ds"], dataset_names=["ev_ds"],
                        task="detect", status="done", model_name="trained/m.pt", params={"imgsz": 640},
                        metrics=[{"epoch": 1, "metrics/mAP50(B)": 0.7}])
    run.save()
    return run, own


def test_a_common_test_set(setup, tmp_path):
    """x is run 1's training picture, w is run 2's; own_val was only run 2's val."""
    from database import EvalRunModel, EvalSetModel, ExportModel
    c = setup["c"]
    both = ExportModel(dataset_id=setup["ds"], tags=["YOLO", "detect", "a", "b"],
                       path=_zip(tmp_path / "both.zip", {"val": ["x", "w", "fresh", "own_val"]}))
    both.save()
    run2, own = _second_run(setup, tmp_path, {"train": ["w"], "val": ["own_val"]})
    try:
        ids = [setup["run"].id, run2.id]
        pick = {"run_ids": ids, "export_id": both.id, "split": "val", "exclude_seen": True}
        preview = c.post("/api/evaluate/preview", json=pick).get_json()
        assert (preview["images"], preview["seen"], preview["evaluated"]) == (4, 2, 2)
        assert {r["run_id"]: r["selection"] for r in preview["per_run"]} == {ids[0]: 0, ids[1]: 1}   # its own val

        r = c.post("/api/evaluate/", json=pick)
        assert r.status_code == 200, r.data
        first, second = r.get_json()["evaluations"]
        assert first["set_id"] == second["set_id"] and first["fingerprint"] == second["fingerprint"]
        assert (first["evaluated_images"], first["set_instances"]) == (2, 4)
        assert first["params"]["common_with"] == [run2.id] and EvalSetModel.objects(id=first["set_id"]).count() == 1
        assert second["params"]["imgsz"] == 640   # each model's own by default

        for row in (first, second):
            E.execute_eval(E.claim_eval(), setup["command"])
            log = c.get(f"/api/evaluate/{row['id']}").get_json()["log_tail"]
            assert "fresh.jpg" in log and "own_val.jpg" in log and "x.jpg" not in log and "'w.jpg'" not in log

        # what it used, to download
        body = c.get(f"/api/evaluate/{first['id']}").get_json()["image_set"]
        assert body["total"] == 2 and body["preview"] == ["d/val/images/fresh.jpg", "d/val/images/own_val.jpg"]
        txt = c.get(f"/api/evaluate/{first['id']}/images?format=txt")
        assert txt.get_data(as_text=True) == "./d/val/images/fresh.jpg\n./d/val/images/own_val.jpg\n"
        assert "attachment" in txt.headers["Content-Disposition"]
        rows = c.get(f"/api/evaluate/{first['id']}/images?format=csv").get_data(as_text=True).lstrip("\ufeff").splitlines()
        assert rows[0] == "file_name,path,instances" and rows[1] == "fresh.jpg,d/val/images/fresh.jpg,2"
        assert c.get(f"/api/evaluate/{first['id']}/images?format=xml").status_code == 400

        # the list stays until the last evaluation that used it is removed
        assert c.delete(f"/api/evaluate/{first['id']}").status_code == 200
        assert EvalSetModel.objects(id=first["set_id"]).count() == 1
        assert c.delete(f"/api/evaluate/{second['id']}").status_code == 200
        assert EvalSetModel.objects(id=first["set_id"]).count() == 0
    finally:
        for doc in (both, own, run2):
            doc.delete()
        EvalRunModel.objects.delete()


def test_mixed_tasks_and_unknown_training_data(setup, tmp_path):
    from database import TrainRunModel
    c = setup["c"]
    run2, own = _second_run(setup, tmp_path, {"train": ["w"]})
    try:
        TrainRunModel.objects(id=run2.id).update(set__task="obb")
        r = c.post("/api/evaluate/", json={"run_ids": [setup["run"].id, run2.id], "export_id": setup["new"].id})
        assert r.status_code == 400 and "different tasks" in r.get_json()["message"]
        TrainRunModel.objects(id=run2.id).update(set__task="detect")
        # its export is gone: what it trained on cannot be left out
        own.delete()
        pick = {"run_ids": [setup["run"].id, run2.id], "export_id": setup["new"].id, "exclude_seen": True}
        assert c.post("/api/evaluate/preview", json=pick).get_json()["known"] is False
        r = c.post("/api/evaluate/", json=pick)
        assert r.status_code == 400 and f"#{run2.id}" in r.get_json()["message"]
        assert c.post("/api/evaluate/", json={"run_ids": [], "export_id": setup["new"].id}).status_code == 400
        assert c.post("/api/evaluate/", json={"run_ids": list(range(1, 11)), "export_id": setup["new"].id}).status_code == 400
    finally:
        run2.delete()
        own.delete()


def test_a_test_part_counts_earlier_evaluations(setup, tmp_path):
    from database import ExportModel, EvalRunModel
    c = setup["c"]
    export = ExportModel(dataset_id=setup["ds"], tags=["YOLO", "detect", "a", "b"],
                         path=_zip(tmp_path / "t.zip", {"test": ["n1"]}))
    export.save()
    try:
        pick = {"run_ids": [setup["run"].id], "export_id": export.id, "split": "test"}
        assert c.post("/api/evaluate/preview", json=pick).get_json()["earlier_test_runs"] == 0
        created = c.post("/api/evaluate/", json=pick).get_json()["evaluations"][0]
        EvalRunModel.objects(id=created["id"]).update(set__status="done")
        assert c.post("/api/evaluate/preview", json=pick).get_json()["earlier_test_runs"] == 1
    finally:
        export.delete()


def test_a_refusal_says_why(setup, monkeypatch):
    created = _start(setup)
    monkeypatch.setenv("FAKE_EVAL", "refuse")
    E.execute_eval(E.claim_eval(), setup["command"])
    body = setup["c"].get(f"/api/evaluate/{created['id']}").get_json()
    assert body["status"] == "failed" and "does not know" in body["error"]


def test_stopping(setup, monkeypatch):
    from database import EvalRunModel
    c = setup["c"]
    queued = _start(setup)
    assert c.delete(f"/api/evaluate/{queued['id']}").status_code == 400   # still active
    assert c.post(f"/api/evaluate/{queued['id']}/stop").status_code == 200
    assert EvalRunModel.objects(id=queued["id"]).first().status == "stopped"
    assert E.claim_eval() is None

    running = _start(setup)
    ev = E.claim_eval()
    monkeypatch.setenv("FAKE_EVAL", "slow")
    ev.update(set__stop_requested=True)
    E.execute_eval(ev, setup["command"])
    row = EvalRunModel.objects(id=running["id"]).first()
    assert row.status == "stopped" and not os.path.exists(os.path.join(E.eval_dir(row.id), "data"))


def test_recover_marks_interrupted_evaluations_failed(setup):
    from database import EvalRunModel
    created = _start(setup)
    E.claim_eval()
    E.recover_evals()
    row = EvalRunModel.objects(id=created["id"]).first()
    assert row.status == "failed" and "restarted" in row.error
