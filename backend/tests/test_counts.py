"""An image's own record of its annotations: how many, which categories (with
those ticked in label mode) and whether it is annotated."""
from .test_save_version import _annotation, _load, _save, _setup


def _stored(image_id):
    """The image as it is in the database (a missing field stays missing)."""
    from database import ImageModel
    return ImageModel._get_collection().find_one({"_id": image_id})


def _before_label_ids(image_id, category_ids, **fields):
    """As an image from before ticks had a field of their own."""
    from database import ImageModel
    ImageModel._get_collection().update_one(
        {"_id": image_id}, {"$unset": {"label_ids": 1}, "$set": {"category_ids": category_ids, **fields}})


def _filtered(client, dataset_id, category_id):
    """The images the dataset page shows for a category."""
    r = client.get(f"/api/dataset/{dataset_id}/data?annotated=true&category_ids__in={category_id}")
    return [i["id"] for i in r.get_json()["images"]]


# ---- categories ticked before label_ids

def test_an_old_tick_is_kept_by_the_first_save(dataset_directory):
    """Any save counts, one that only stores the tool settings too."""
    owner, image_id = _setup(dataset_directory, "cnt_tick")
    cats = [c["id"] for c in _load(owner, image_id)["categories"]]
    _before_label_ids(image_id, [cats[1]])
    assert _save(owner, image_id, []).status_code == 200
    image = _stored(image_id)
    assert (image.get("label_ids"), image["category_ids"]) == ([cats[1]], [cats[1]])
    assert (image["num_annotations"], image["annotated"]) == (0, False)


def test_an_old_tick_is_kept_when_drawing_comes_first(dataset_directory):
    """The annotator creates the annotation before it saves: by then the image
    has one, and the tick could no longer be told from a leftover."""
    owner, image_id = _setup(dataset_directory, "cnt_draw")
    cats = [c["id"] for c in _load(owner, image_id)["categories"]]
    _before_label_ids(image_id, [cats[1]])
    _annotation(owner, image_id, cats[0])
    image = _stored(image_id)
    assert (image.get("label_ids"), sorted(image["category_ids"])) == ([cats[1]], sorted(cats))
    assert image["num_annotations"] == 1


def test_an_old_tick_is_kept_when_a_model_runs_first(dataset_directory):
    from database import DatasetModel, ImageModel
    from webserver.util.preannotate import CategoryResolver, apply_predictions
    from webserver.util.trash import refresh_image
    owner, image_id = _setup(dataset_directory, "cnt_model")
    loaded = _load(owner, image_id)
    cats = [c["id"] for c in loaded["categories"]]
    _before_label_ids(image_id, [cats[1]])
    image = ImageModel.objects(id=image_id).first()
    resolver = CategoryResolver(DatasetModel.objects(id=image.dataset_id).first())
    assert apply_predictions(image, [{"class_name": "cnt_model_a", "segmentation": [[1, 1, 9, 1, 9, 9, 1, 9]],
                                      "bbox": [1, 1, 8, 8], "area": 64}], resolver) == 1
    refresh_image(image_id)
    image = _stored(image_id)
    assert (image.get("label_ids"), sorted(image["category_ids"])) == ([cats[1]], sorted(cats))


def test_leftovers_are_not_taken_for_ticks(dataset_directory):
    """A category the dataset does not have (written by an older import), and
    one of an annotation that was deleted."""
    owner, image_id = _setup(dataset_directory, "cnt_left")
    cats = [c["id"] for c in _load(owner, image_id)["categories"]]
    _before_label_ids(image_id, [99999])
    assert _save(owner, image_id, []).status_code == 200
    assert (_stored(image_id).get("label_ids"), _stored(image_id)["category_ids"]) == ([], [])

    ann = _annotation(owner, image_id, cats[0])
    assert owner.delete(f"/api/annotation/{ann}").status_code == 200
    _before_label_ids(image_id, [cats[0]])
    assert _save(owner, image_id, []).status_code == 200
    assert (_stored(image_id).get("label_ids"), _stored(image_id)["category_ids"]) == ([], [])


def test_old_ticks_are_looked_for_once(dataset_directory):
    """Afterwards label_ids is what counts: a tick taken away stays away, and
    what a removed annotation leaves behind does not become one."""
    from database import AnnotationModel, ImageModel
    owner, image_id = _setup(dataset_directory, "cnt_once")
    cats = [c["id"] for c in _load(owner, image_id)["categories"]]
    _before_label_ids(image_id, [cats[1]])
    version = _load(owner, image_id)["image"].get("version", 0)
    assert _save(owner, image_id, [], version=version, labels=[]).status_code == 200
    assert (_stored(image_id).get("label_ids"), _stored(image_id)["category_ids"]) == ([], [])

    _before_label_ids(image_id, [])
    ann = _annotation(owner, image_id, cats[0])
    AnnotationModel.objects(id=ann).delete()  # for good, as undoing a copy does
    assert ImageModel.objects(id=image_id).first().category_ids == [cats[0]]
    assert _save(owner, image_id, []).status_code == 200
    assert (_stored(image_id).get("label_ids"), _stored(image_id)["category_ids"]) == ([], [])


# ---- clearing an image

def test_clearing_keeps_the_ticks(dataset_directory):
    """The filter by category looks at category_ids: a ticked image is still
    found right after its annotations are cleared, not only after a save."""
    owner, image_id = _setup(dataset_directory, "cnt_clear")
    loaded = _load(owner, image_id)
    cats, ds = [c["id"] for c in loaded["categories"]], loaded["dataset"]["id"]
    _annotation(owner, image_id, cats[0])
    version = _load(owner, image_id)["image"]["version"]
    assert _save(owner, image_id, [], version=version, labels=cats).status_code == 200

    r = owner.delete(f"/api/image/{image_id}/annotations")
    assert r.status_code == 200 and r.get_json()["deleted"] == 1
    image = _stored(image_id)
    assert (image["num_annotations"], image["annotated"], image["category_ids"]) == (0, False, [cats[1]])
    assert r.get_json()["category_ids"] == [cats[1]]  # what the page shows as ticked
    assert {c: _filtered(owner, ds, c) for c in cats} == {cats[0]: [], cats[1]: [image_id]}


def test_clearing_an_image_with_a_class_leaves_it_annotated(dataset_directory):
    from database import AnnotationModel
    owner, image_id = _setup(dataset_directory, "cnt_clear_class")
    cat = _load(owner, image_id)["categories"][0]["id"]
    _annotation(owner, image_id, cat)
    assert owner.post(f"/api/image/{image_id}/class", json={"category_id": cat}).status_code == 200
    assert owner.delete(f"/api/image/{image_id}/annotations").status_code == 200
    image = _stored(image_id)
    assert (image["num_annotations"], image["annotated"], image["image_class"]) == (0, True, cat)

    # and it can still be taken back
    ids = [a.id for a in AnnotationModel.objects(image_id=image_id, deleted=True)]
    r = owner.post("/api/trash/restore", json={"items": [{"type": "annotation", "ids": ids}]})
    assert r.status_code == 200, r.data
    image = _stored(image_id)
    assert (image["num_annotations"], image["annotated"], image["category_ids"]) == (1, True, [cat])


# ---- copying annotations from another image

def _second_image(client, dataset_directory, name, dataset_id):
    import os
    from PIL import Image
    Image.new("RGB", (200, 100), (90, 10, 40)).save(os.path.join(dataset_directory, name, "p1.jpg"))
    assert client.get(f"/api/dataset/{dataset_id}/scan").status_code == 200
    images = client.get(f"/api/dataset/{dataset_id}/data").get_json()["images"]
    return next(i["id"] for i in images if i["file_name"] == "p1.jpg")


def test_copied_annotations_are_found_by_category(dataset_directory):
    owner, source = _setup(dataset_directory, "cnt_copy")
    loaded = _load(owner, source)
    cats, ds = [c["id"] for c in loaded["categories"]], loaded["dataset"]["id"]
    target = _second_image(owner, dataset_directory, "cnt_copy", ds)
    _annotation(owner, source, cats[0])
    _before_label_ids(target, [cats[1]])  # ticked before, and nothing drawn yet

    r = owner.post(f"/api/image/copy/{source}/{target}/annotations", json={"category_ids": []})
    assert r.status_code == 200 and r.get_json()["annotations_created"] == 1, r.data
    image = _stored(target)
    assert (image["num_annotations"], image["annotated"], sorted(image["category_ids"])) == (1, True, sorted(cats))
    assert image["regenerate_thumbnail"] is True
    assert sorted(_filtered(owner, ds, cats[0])) == sorted([source, target])

    # taken back: as it was
    r = owner.post(f"/api/image/copy/{target}/annotations/undo", json={"ids": r.get_json()["ids"]})
    assert r.get_json() == {"removed": 1}
    image = _stored(target)
    assert (image["num_annotations"], image["annotated"], image["category_ids"]) == (0, False, [cats[1]])


def test_a_copy_puts_a_wrong_count_right(dataset_directory):
    """The copies were added to the stored number, right or wrong."""
    owner, source = _setup(dataset_directory, "cnt_copy_wrong")
    loaded = _load(owner, source)
    cat, ds = loaded["categories"][0]["id"], loaded["dataset"]["id"]
    target = _second_image(owner, dataset_directory, "cnt_copy_wrong", ds)
    _annotation(owner, source, cat)
    _before_label_ids(target, [], num_annotations=16)
    r = owner.post(f"/api/image/copy/{source}/{target}/annotations", json={"category_ids": []})
    assert r.get_json()["annotations_created"] == 1
    assert _stored(target)["num_annotations"] == 1


# ---- other ways to add annotations

def test_an_annotation_created_with_its_keypoints_is_counted(dataset_directory):
    """The page creates them empty and saves afterwards; pasting one, or a
    script that uses the API, sends the shape at once."""
    owner, image_id = _setup(dataset_directory, "cnt_create")
    cat = _load(owner, image_id)["categories"][0]["id"]
    r = owner.post("/api/annotation/", json={"image_id": image_id, "category_id": cat, "keypoints": [10, 10, 2]})
    assert r.status_code == 200, r.data
    image = _stored(image_id)
    assert (image["num_annotations"], image["annotated"], image["category_ids"]) == (1, True, [cat])


def test_an_import_that_fails_half_way_leaves_right_counts(dataset_directory):
    """The annotations it had made stay, so the image has them."""
    import pytest
    from database import AnnotationModel, DatasetModel, TaskModel
    from workers.tasks import import_annotations
    owner, image_id = _setup(dataset_directory, "cnt_import")
    cats = [c["id"] for c in _load(owner, image_id)["categories"]]
    _before_label_ids(image_id, [cats[1]])
    dataset = DatasetModel.objects(name="cnt_import").first()
    box = {"image_id": 1, "category_id": 1, "area": 100, "bbox": [1, 1, 10, 10],
           "segmentation": [[1, 1, 11, 1, 11, 11, 1, 11]]}
    coco = {"images": [{"id": 1, "file_name": "p0.jpg"}], "categories": [{"id": 1, "name": "cnt_import_a"}],
            "annotations": [{**box, "id": 1}, {**box, "id": 2, "keypoints": None}]}
    task = TaskModel(name="import", group="Annotation Import", dataset_id=dataset.id)
    task.save()
    with pytest.raises(TypeError):
        import_annotations(task.id, dataset.id, coco)
    assert AnnotationModel.objects(image_id=image_id, deleted=False).count() == 1
    image = _stored(image_id)
    assert (image["num_annotations"], image["annotated"], sorted(image["category_ids"])) == (1, True, sorted(cats))
    assert image["label_ids"] == [cats[1]]


def test_an_import_counts_images_as_a_save_does(dataset_directory):
    """The file also lists images without annotations (backgrounds, or not
    done yet): those are not annotated because of it. What an image has
    already stays: annotations, its class, ticks."""
    from database import DatasetModel, ImageModel, TaskModel, recount
    from workers.tasks import import_annotations
    owner, first = _setup(dataset_directory, "cnt_listed")
    loaded = _load(owner, first)
    (a, b), ds = [c["id"] for c in loaded["categories"]], loaded["dataset"]["id"]
    second = _second_image(owner, dataset_directory, "cnt_listed", ds)
    images = {"gets_one": first, "only_listed": second}
    for i, name in enumerate(("has_one", "has_a_class", "ticked", "wrong_id")):
        images[name] = 500000 + i
        ImageModel._get_collection().insert_one(
            {**_stored(second), "_id": images[name], "file_name": f"{name}.jpg", "path": f"/x/cnt_listed/{name}.jpg"})
    _annotation(owner, images["has_one"], b)
    _before_label_ids(images["has_a_class"], [], image_class=a, annotated=True)
    _before_label_ids(images["ticked"], [b])
    _before_label_ids(images["wrong_id"], [90001])
    ImageModel.objects(id__in=list(images.values())).update(regenerate_thumbnail=False)

    files = {n: _stored(i)["file_name"] for n, i in images.items()}
    numbers = {n: k for k, n in enumerate(images, 1)}
    coco = {"images": [{"id": numbers[n], "file_name": files[n]} for n in images],
            "categories": [{"id": 1, "name": "cnt_listed_a"}],
            "annotations": [{"id": 1, "image_id": numbers["gets_one"], "category_id": 1, "area": 100,
                             "bbox": [1, 1, 10, 10], "segmentation": [[1, 1, 11, 1, 11, 11, 1, 11]]}]}
    task = TaskModel(name="import", group="Annotation Import", dataset_id=ds)
    task.save()
    import_annotations(task.id, ds, coco)
    assert TaskModel.objects(id=task.id).first().completed

    stored = {n: _stored(i) for n, i in images.items()}
    assert {n: (i["num_annotations"], i["annotated"], i["category_ids"]) for n, i in stored.items()} == {
        "gets_one": (1, True, [a]), "only_listed": (0, False, []), "has_one": (1, True, [b]),
        "has_a_class": (0, True, []), "ticked": (0, False, [b]), "wrong_id": (0, False, [])}
    assert stored["gets_one"]["regenerate_thumbnail"] is True
    # so there is nothing left for the recount to put right
    assert not [c for c in recount.survey()["changes"] if c["id"] in images.values()]
