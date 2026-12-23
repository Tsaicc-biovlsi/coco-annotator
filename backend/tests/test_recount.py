"""python -m database.recount: puts right what images record about their
annotations. It reports; only --apply writes, and only those four fields."""
import copy
import itertools
import json

import pytest

from .test_counts import _before_label_ids, _second_image, _stored
from .test_save_version import _annotation, _load, _setup

_numbers = itertools.count(1)
FIELDS = ("num_annotations", "annotated", "category_ids", "label_ids")


def _everything():
    """All the documents of the site, as they are stored."""
    from database import ImageModel
    db = ImageModel._get_collection().database
    return {name: {d["_id"]: copy.deepcopy(d) for d in db[name].find()} for name in db.list_collection_names()}


def _without_the_fields(data):
    images = {i: {k: v for k, v in d.items() if k not in FIELDS} for i, d in data["image_model"].items()}
    return {**data, "image_model": images}


def _report(capsys, *args):
    from database import recount
    capsys.readouterr()
    recount.main([*args, "--json"])
    return json.loads(capsys.readouterr().out)


@pytest.fixture
def images(dataset_directory, capsys):
    """One of each kind, by name: (id, what it should say afterwards)."""
    from database import AnnotationModel, ImageModel, recount
    recount.main(["--apply"])  # what other tests left
    number = next(_numbers)
    name = f"recount_ds{number}"
    owner, first = _setup(dataset_directory, name)
    loaded = _load(owner, first)
    a, b = [c["id"] for c in loaded["categories"]]
    ds = loaded["dataset"]["id"]
    second = _second_image(owner, dataset_directory, name, ds)
    made = [first, second]
    for i in range(2, 9):
        doc = {**_stored(second), "_id": 100000 * number + i, "file_name": f"p{i}.jpg", "path": f"/x/{name}/p{i}.jpg"}
        ImageModel._get_collection().insert_one(doc)
        made.append(doc["_id"])
    too_many, too_few, wrong_id, tick, leftover, classed, marked, right, other = made

    def record(n, annotated, categories, labels):
        return dict(zip(FIELDS, (n, annotated, categories, labels)))

    expected = {}
    for image_id, stored in ((too_many, 16), (too_few, 0), (wrong_id, 1), (right, 1)):
        _annotation(owner, image_id, a)
        _before_label_ids(image_id, [a], num_annotations=stored, annotated=True)
        expected[image_id] = record(1, True, [a], [])
    _before_label_ids(too_few, [], annotated=False)
    _before_label_ids(wrong_id, [90001, a])            # an older import's number for it
    _before_label_ids(tick, [b])                       # ticked, never drawn on
    expected[tick] = record(0, False, [b], [b])
    ann = _annotation(owner, leftover, a)
    AnnotationModel.objects(id=ann).update(deleted=True)
    _before_label_ids(leftover, [a], num_annotations=1, annotated=True)
    expected[leftover] = record(0, False, [], [])
    _before_label_ids(classed, [], image_class=a, annotated=False)
    expected[classed] = record(0, True, [], [])
    _before_label_ids(marked, [], annotated=True)      # in an imported file, without annotations
    expected[marked] = record(0, False, [], [])
    ImageModel.objects(id=other).update(label_ids=[b], category_ids=[b, 90001])  # ticks have their field already
    expected[other] = record(0, False, [b], [b])
    # work that must not be touched
    ImageModel.objects(id__in=made).update(status="approved", reviewed_by="someone", version=7)
    names = ("too_many", "too_few", "wrong_id", "tick", "leftover", "classed", "marked", "right", "other")
    return {n: (i, expected[i]) for n, i in zip(names, made)}


def test_the_report_changes_nothing(images, capsys):
    before = _everything()
    report = _report(capsys)
    assert _everything() == before
    assert (report["applied"], report["to_change"]) == (False, 8)  # all but "right"
    assert (report["too_many"], report["too_few"], report["ticks_kept"]) == (2, 1, 1)
    assert report["annotated"] == {"to_true": 2, "to_false": 2}
    changes = {c["id"]: c for c in report["changes"]}
    assert set(changes) == {i for n, (i, _) in images.items() if n != "right"}
    tick = changes[images["tick"][0]]
    assert (tick["from"], tick["to"]) == ({"label_ids": None}, {"label_ids": images["tick"][1]["label_ids"]})
    many = changes[images["too_many"][0]]
    assert (many["from"]["num_annotations"], many["to"]["num_annotations"]) == (16, 1)

    # as people read it
    from database import recount
    recount.main([])
    out = capsys.readouterr().out
    assert "recount_ds" in out and "Nothing was changed" in out and "--apply" in out
    assert _everything() == before


def test_apply_changes_those_four_fields_only(images, capsys):
    before = _everything()
    report = _report(capsys, "--apply")
    assert report["applied"] is True and report["to_change"] == 8
    after = _everything()
    assert _without_the_fields(after) == _without_the_fields(before)
    for name, (image_id, expected) in images.items():
        if name == "right":  # left alone altogether
            assert after["image_model"][image_id] == before["image_model"][image_id]
        else:
            assert {k: after["image_model"][image_id].get(k) for k in FIELDS} == expected, name
    # once is enough
    assert _report(capsys)["to_change"] == 0


def test_it_says_what_a_save_would(images, capsys):
    """The same rule as the site's own recount."""
    from webserver.util.trash import refresh_image
    told = {c["id"]: c["to"] for c in _report(capsys)["changes"]}
    for name, (image_id, expected) in images.items():
        refresh_image(image_id, thumbnail=False)
        image = _stored(image_id)
        assert {k: image[k] for k in FIELDS} == expected, name
        assert all(image[k] == v for k, v in told.get(image_id, {}).items()), name


def test_a_shape_without_its_area_is_filled_in_first(dataset_directory, capsys):
    """Stored before the site worked it out: the image did not count it."""
    from database import AnnotationModel, recount
    recount.main(["--apply"])
    name = f"recount_ds{next(_numbers)}"
    owner, image_id = _setup(dataset_directory, name)
    cat = _load(owner, image_id)["categories"][0]["id"]

    def stored(segmentation, **fields):
        r = owner.post("/api/annotation/", json={"image_id": image_id, "category_id": cat, "segmentation": segmentation})
        ann = r.get_json()["id"]
        AnnotationModel._get_collection().update_one({"_id": ann}, {"$set": {"area": 0, "bbox": [0, 0, 0, 0], **fields}})
        return ann

    def square(x):
        return [[x, 10, x + 20, 10, x + 20, 30, x, 30]]

    both, box_kept = stored(square(10)), stored(square(40), bbox=[1, 2, 3, 4], area=None)
    sliver = stored([[154.5, 80.4, 156.4, 81.2, 154.5, 80.5]])
    with_keypoints, deleted = stored(square(70), keypoints=[80, 20, 2]), stored(square(100), deleted=True)
    _before_label_ids(image_id, [cat], num_annotations=1, annotated=True)  # (the one with keypoints)

    before = _everything()
    report = _report(capsys)
    assert _everything() == before
    assert report["areas"] == {"to_fill": 2, "none_to_fill": 1}
    assert {a["id"]: (a["from"], a["to"]) for a in report["annotations"]} == {
        both: ({"area": 0, "bbox": [0, 0, 0, 0]}, {"area": 400, "bbox": [10, 10, 20, 20]}),
        box_kept: ({"area": None}, {"area": 400})}
    assert [(c["id"], c["from"]["num_annotations"], c["to"]["num_annotations"]) for c in report["changes"]] == [
        (image_id, 1, 3)]
    recount.main([])
    assert "2 to fill in, 1 have none" in capsys.readouterr().out

    _report(capsys, "--apply")
    after = _everything()
    sizes = {i: (a["area"], a["bbox"]) for i, a in after["annotation_model"].items()}
    assert (sizes[both], sizes[box_kept]) == ((400, [10, 10, 20, 20]), (400, [1, 2, 3, 4]))
    assert _stored(image_id)["num_annotations"] == 3
    # nothing else of them, and nothing of the others
    for data in (before, after):
        for i in (both, box_kept):
            data["annotation_model"][i].pop("area"), data["annotation_model"][i].pop("bbox")
    assert _without_the_fields(after) == _without_the_fields(before)
    assert {sliver, with_keypoints, deleted} <= set(after["annotation_model"])
    again = _report(capsys)
    assert (again["to_change"], again["areas"]) == (0, {"to_fill": 0, "none_to_fill": 1})
