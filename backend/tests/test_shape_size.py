"""An annotation that comes with a shape but without its area or box (a COCO
file, the "annotate image" button, a script) gets those a save would store."""
import json

import pytest

from .test_counts import _filtered, _second_image, _stored
from .test_save_version import _load, _save, _setup

# on a 200 x 100 image
SHAPES = {
    "rectangle": [[30, 20, 90, 20, 90, 60, 30, 60]],
    "concave, fractions": [[10.255, 10.5, 80.75, 12.333, 60.1, 40.9, 95.4, 81.27, 12.6, 70.45, 33.3, 41.8]],
    "two parts that overlap": [[10, 10, 60, 10, 60, 50, 10, 50], [40, 30, 120, 30, 120, 80, 40, 80]],
    "partly outside": [[150, 60, 240, 60, 240, 130, 150, 130]],
    "with a line": [[20, 20, 70, 20, 45, 66], [100, 10, 150, 60]],
}


def _annotation(ann_id):
    from database import AnnotationModel
    return AnnotationModel._get_collection().find_one({"_id": ann_id})


def _size(ann_id):
    stored = _annotation(ann_id)
    return stored["area"], stored["bbox"]


def _saved_size(client, image_id, category_id, ann_id, polygons):
    """What the annotator stores when it saves the same shape."""
    paths = [["Path", {"closed": True, "segments": [[x - 100, y - 50] for x, y in zip(p[0::2], p[1::2])]}]
             for p in polygons]
    r = _save(client, image_id, [{"id": category_id, "annotations": [
        {"id": ann_id, "compoundPath": ["CompoundPath", {"children": paths}]}]}],
        version=_load(client, image_id)["image"].get("version", 0))
    assert r.status_code == 200, r.data
    return _size(ann_id)


def _import(client, dataset_id, annotations, file_name="p0.jpg", category=None):
    from database import TaskModel
    from workers.tasks import import_annotations
    task = TaskModel(name="import", group="Annotation Import", dataset_id=dataset_id)
    task.save()
    import_annotations(task.id, dataset_id, {
        "images": [{"id": 1, "file_name": file_name}], "categories": [{"id": 1, "name": category}],
        "annotations": [{"id": n, "image_id": 1, "category_id": 1, **a} for n, a in enumerate(annotations, 1)]})
    from database import AnnotationModel
    return [a.id for a in AnnotationModel.objects(import_task=task.id).order_by("id")]


@pytest.mark.parametrize("shape", SHAPES)
def test_created_with_a_shape_it_has_the_size_a_save_gives(dataset_directory, shape):
    name = f"size_{list(SHAPES).index(shape)}"
    owner, image_id = _setup(dataset_directory, name)
    cat = _load(owner, image_id)["categories"][0]["id"]
    r = owner.post("/api/annotation/", json={"image_id": image_id, "category_id": cat, "segmentation": SHAPES[shape]})
    assert r.status_code == 200, r.data
    created = r.get_json()
    area, bbox = _size(created["id"])
    assert area > 0 and bbox[2] > 0 and bbox[3] > 0
    assert (created["area"], created["bbox"]) == (area, bbox)  # the page has it too
    assert _annotation(created["id"])["segmentation"] == SHAPES[shape]
    assert _saved_size(owner, image_id, cat, created["id"], SHAPES[shape]) == (area, bbox)


@pytest.mark.parametrize("shape", SHAPES)
def test_imported_with_a_shape_it_has_the_size_a_save_gives(dataset_directory, shape):
    name = f"size_import_{list(SHAPES).index(shape)}"
    owner, image_id = _setup(dataset_directory, name)
    loaded = _load(owner, image_id)
    cat, ds = loaded["categories"][0]["id"], loaded["dataset"]["id"]
    [ann] = _import(owner, ds, [{"segmentation": SHAPES[shape]}], category=name + "_a")
    size = _size(ann)
    assert size[0] > 0
    assert _saved_size(owner, image_id, cat, ann, SHAPES[shape]) == size


def test_what_the_file_says_is_kept(dataset_directory):
    """Only what is missing is worked out."""
    owner, image_id = _setup(dataset_directory, "size_keep")
    ds = _load(owner, image_id)["dataset"]["id"]
    square = lambda x: [[x, 10, x + 20, 10, x + 20, 30, x, 30]]  # noqa: E731
    ids = _import(owner, ds, [
        {"segmentation": square(10), "area": 7, "bbox": [1, 2, 3, 4]},
        {"segmentation": square(40), "area": 7},
        {"segmentation": square(70), "bbox": [1, 2, 3, 4]},
        {"segmentation": square(100), "area": 0, "bbox": [0, 0, 0, 0]},
        {"segmentation": square(130), "area": None, "bbox": None},
    ], category="size_keep_a")
    assert [_size(i) for i in ids] == [
        (7, [1, 2, 3, 4]), (7, [40, 10, 20, 20]), (400, [1, 2, 3, 4]),
        (400, [100, 10, 20, 20]), (400, [130, 10, 20, 20])]
    assert _stored(image_id)["num_annotations"] == 5


def test_it_counts_and_is_copied_and_exported(dataset_directory):
    owner, image_id = _setup(dataset_directory, "size_use")
    loaded = _load(owner, image_id)
    cat, ds = loaded["categories"][0]["id"], loaded["dataset"]["id"]
    target = _second_image(owner, dataset_directory, "size_use", ds)
    r = owner.post("/api/annotation/", json={"image_id": image_id, "category_id": cat,
                                             "segmentation": SHAPES["rectangle"]})
    assert r.status_code == 200, r.data
    image = _stored(image_id)
    assert (image["num_annotations"], image["annotated"]) == (1, True)
    assert _filtered(owner, ds, cat) == [image_id]
    r = owner.post(f"/api/image/copy/{image_id}/{target}/annotations", json={"category_ids": []})
    assert r.get_json()["annotations_created"] == 1
    coco = owner.get(f"/api/dataset/{ds}/coco").get_json()
    assert [(a["area"], a["bbox"]) for a in coco["annotations"]] == [(2400, [30, 20, 60, 40])] * 2


@pytest.mark.parametrize("segmentation", [
    [[10, 10, 50, 50]], [[10, 10]], [[]], [[5, 5, 5, 5, 5, 5]], [["a", "b", "c", "d", "e", "f"]],
    [[1e12, 10, 50, 1e12, 10, 60]], [[float("nan"), 1, 20, 1, 20, 20]],
], ids=["a line", "a point", "nothing", "no size", "no numbers", "far away", "nan"])
def test_without_an_area_to_work_out_it_stays_as_it_was(dataset_directory, segmentation):
    from database import AnnotationModel, ImageModel
    image = ImageModel.objects(path="/x/size_none.jpg").first() or ImageModel(
        path="/x/size_none.jpg", file_name="size_none.jpg", dataset_id=1, width=200, height=100).save()
    annotation = AnnotationModel(image_id=image.id, category_id=1, segmentation=json.loads(json.dumps(segmentation)))
    annotation.save()
    assert _size(annotation.id) == (0, [0, 0, 0, 0])
    annotation.delete()
