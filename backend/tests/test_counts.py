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
