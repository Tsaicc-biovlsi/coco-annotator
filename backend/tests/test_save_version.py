"""Saving from the annotator writes only what the page changed, and a page
whose copy of the image is out of date is refused instead of overwriting
what another page (of the same account too) has saved."""
import os

import pytest

from webserver.util.passwords import hash_password
from .test_edit_lock import _sockets


def _login(username):
    from database import UserModel
    from webserver import app
    UserModel.objects(username=username).delete()
    UserModel(username=username, password=hash_password("pw"), name=username).save()
    c = app.test_client()
    assert c.post("/api/user/login", json={"username": username, "password": "pw"}).status_code == 200
    return c


def _setup(dataset_directory, name):
    """A dataset with one 200 x 100 image, two categories and one box."""
    from PIL import Image
    owner = _login(name)
    r = owner.post("/api/dataset/", json={"name": name, "categories": [name + "_a", name + "_b"]})
    assert r.status_code == 200, r.data
    ds = r.get_json()["id"]
    folder = os.path.join(dataset_directory, name)
    os.makedirs(folder, exist_ok=True)
    Image.new("RGB", (200, 100), (10, 80, 120)).save(os.path.join(folder, "p0.jpg"))
    assert owner.get(f"/api/dataset/{ds}/scan").status_code == 200
    image_id = owner.get(f"/api/dataset/{ds}/data").get_json()["images"][0]["id"]
    return owner, image_id


def _load(client, image_id):
    r = client.get(f"/api/annotator/data/{image_id}")
    assert r.status_code == 200, r.data
    return r.get_json()


def _compound(x, y, w, h):
    """A box as paper.js exports it (its origin is the image's centre)."""
    points = [[x - 100, y - 50], [x + w - 100, y - 50], [x + w - 100, y + h - 50], [x - 100, y + h - 50]]
    return ["CompoundPath", {"children": [["Path", {"segments": points, "closed": True}]]}]


def _annotation(client, image_id, category_id, box=(10, 10, 40, 30)):
    r = client.post("/api/annotation/", json={"image_id": image_id, "category_id": category_id})
    assert r.status_code == 200, r.data
    ann = r.get_json()["id"]
    if box:
        r = _save(client, image_id, [{"id": category_id, "annotations": [
            {"id": ann, "isbbox": True, "metadata": {}, "keypoints": [], "compoundPath": _compound(*box)}]}],
            version=_load(client, image_id)["image"].get("version", 0))
        assert r.status_code == 200, r.data
    return ann


def _save(client, image_id, categories, version=None, page="page-1", **image):
    body = {"page": page, "user": {}, "image": {"id": image_id, **image}, "categories": categories}
    if version is not None:
        body["image"]["version"] = version
    return client.post("/api/annotator/data", json=body)


# ---- a. category settings

def test_a_save_without_category_settings_leaves_them_alone(dataset_directory):
    """The categories page set keypoints and a colour after the annotator was
    opened; saving a box there must not put the old settings back."""
    from database import CategoryModel
    owner, image_id = _setup(dataset_directory, "ver_cat")
    data = _load(owner, image_id)
    cat = data["categories"][0]["id"]
    ann = _annotation(owner, image_id, cat)
    version = _load(owner, image_id)["image"].get("version", 0)
    CategoryModel.objects(id=cat).update(
        color="#123456", keypoint_labels=["head", "tail"], keypoint_edges=[[1, 2]], keypoint_colors=["#ff0000", "#00ff00"])

    r = _save(owner, image_id, [{"id": cat, "annotations": [{"id": ann, "metadata": {"note": "x"}}]}], version=version)
    assert r.status_code == 200, r.data
    stored = CategoryModel.objects(id=cat).first()
    assert stored.color == "#123456"
    assert list(stored.keypoint_labels) == ["head", "tail"]
    assert [list(e) for e in stored.keypoint_edges] == [[1, 2]]
    assert list(stored.keypoint_colors) == ["#ff0000", "#00ff00"]


def test_only_the_changed_category_setting_is_written(dataset_directory):
    from database import CategoryModel
    owner, image_id = _setup(dataset_directory, "ver_cat2")
    cat = _load(owner, image_id)["categories"][0]["id"]
    CategoryModel.objects(id=cat).update(color="#123456", keypoint_labels=["head"], keypoint_colors=["#ff0000"])
    r = _save(owner, image_id, [{"id": cat, "color": "#abcdef"}], version=0)
    assert r.status_code == 200, r.data
    stored = CategoryModel.objects(id=cat).first()
    assert stored.color == "#abcdef" and list(stored.keypoint_labels) == ["head"]


# ---- b. annotations: only what is in the save

def test_an_entry_without_keypoints_or_shape_keeps_them(dataset_directory):
    from database import AnnotationModel
    owner, image_id = _setup(dataset_directory, "ver_part")
    cat = _load(owner, image_id)["categories"][0]["id"]
    ann = _annotation(owner, image_id, cat)
    AnnotationModel.objects(id=ann).update(keypoints=[5, 6, 2], color="#010203")
    version = _load(owner, image_id)["image"].get("version", 0)
    # time spent on it only (it was looked at, not changed)
    start = 1766490000000
    r = _save(owner, image_id, [{"id": cat, "annotations": [
        {"id": ann, "sessions": [{"start": start, "milliseconds": 1500, "tools": ["Select"]}]}]}], version=version)
    assert r.status_code == 200, r.data
    stored = AnnotationModel.objects(id=ann).first()
    assert list(stored.keypoints) == [5, 6, 2] and stored.color == "#010203"
    assert stored.isbbox is True and stored.milliseconds == 1500


# ---- c. counts come from the database

def test_counts_and_categories_come_from_the_database(dataset_directory):
    """A page that saves one of two annotations: both are counted."""
    from database import ImageModel
    owner, image_id = _setup(dataset_directory, "ver_count")
    cats = [c["id"] for c in _load(owner, image_id)["categories"]]
    first = _annotation(owner, image_id, cats[0])
    second = _annotation(owner, image_id, cats[1], box=(60, 20, 30, 30))
    _annotation(owner, image_id, cats[1], box=None)  # created, not drawn yet: does not count
    version = _load(owner, image_id)["image"].get("version", 0)
    r = _save(owner, image_id, [{"id": cats[1], "annotations": [{"id": second, "metadata": {"n": 1}}]}],
              version=version, category_ids=[])
    assert r.status_code == 200, r.data
    image = ImageModel.objects(id=image_id).first()
    assert (image.num_annotations, image.annotated, sorted(image.category_ids)) == (2, True, sorted(cats))

    # nothing sent at all (only the tool settings): still right
    assert _save(owner, image_id, [], version=version + 1).status_code == 200
    image.reload()
    assert (image.num_annotations, image.annotated) == (2, True)

    for ann in (first, second):
        assert owner.delete(f"/api/annotation/{ann}").status_code == 200
    assert _save(owner, image_id, [], version=version + 1).status_code == 200
    image.reload()
    assert (image.num_annotations, image.annotated, list(image.category_ids)) == (0, False, [])


def test_an_image_with_a_class_stays_annotated(dataset_directory):
    from database import ImageModel
    owner, image_id = _setup(dataset_directory, "ver_class")
    cat = _load(owner, image_id)["categories"][0]["id"]
    ImageModel.objects(id=image_id).update(image_class=cat, annotated=True)
    assert _save(owner, image_id, [], version=0, metadata={"a": 1}).status_code == 200
    image = ImageModel.objects(id=image_id).first()
    assert image.annotated is True and image.metadata == {"a": 1}


def test_categories_ticked_in_label_mode_are_kept(dataset_directory):
    """Label mode ticks categories without drawing: they are the image's
    categories too, next to those of its annotations."""
    from database import ImageModel
    owner, image_id = _setup(dataset_directory, "ver_label")
    cats = [c["id"] for c in _load(owner, image_id)["categories"]]
    ann = _annotation(owner, image_id, cats[0])
    version = _load(owner, image_id)["image"]["version"]
    assert _save(owner, image_id, [], version=version, labels=cats).status_code == 200
    image = ImageModel.objects(id=image_id).first()
    assert sorted(image.category_ids) == sorted(cats) and image.num_annotations == 1
    # a later save in the drawing mode keeps the tick; so does a delete
    r = _save(owner, image_id, [{"id": cats[0], "annotations": [{"id": ann, "metadata": {}}]}], version=version + 1)
    assert r.status_code == 200, r.data
    assert owner.delete(f"/api/annotation/{ann}").status_code == 200
    image.reload()
    assert list(image.category_ids) == [cats[1]] and image.annotated is False
    # unticked again
    assert _save(owner, image_id, [], version=version + 2, labels=[]).status_code == 200
    image.reload()
    assert list(image.category_ids) == []


# ---- e. the version

def test_a_page_with_an_older_version_is_refused(dataset_directory):
    """Two pages of the same account. The first moves the box and saves; the
    second still has the old one and must not put it back."""
    from database import AnnotationModel, ImageModel
    owner, image_id = _setup(dataset_directory, "ver_two")
    cat = _load(owner, image_id)["categories"][0]["id"]
    ann = _annotation(owner, image_id, cat)
    one, two = _load(owner, image_id), _load(owner, image_id)
    assert one["image"]["version"] == two["image"]["version"]

    def entry(x):
        return [{"id": cat, "annotations": [{"id": ann, "isbbox": True, "metadata": {}, "keypoints": [x, 5, 2],
                                             "compoundPath": _compound(x, 10, 40, 30)}]}]

    r = _save(owner, image_id, entry(80), version=one["image"]["version"], page="one")
    assert r.status_code == 200, r.data
    assert r.get_json()["version"] == one["image"]["version"] + 1

    r = _save(owner, image_id, entry(20), version=two["image"]["version"], page="two")
    assert r.status_code == 409
    answer = r.get_json()
    assert answer["success"] is False and answer["code"] == "version"
    assert answer["version"] == one["image"]["version"] + 1 and "locked_by" not in answer
    stored = AnnotationModel.objects(id=ann).first()
    assert list(stored.keypoints) == [80, 5, 2] and stored.bbox[0] == pytest.approx(80, abs=1)
    assert ImageModel.objects(id=image_id).first().version == one["image"]["version"] + 1

    # loaded again: it may save
    again = _load(owner, image_id)["image"]["version"]
    assert _save(owner, image_id, entry(30), version=again, page="two").status_code == 200


def test_a_page_whose_last_save_got_no_answer_may_go_on(dataset_directory):
    """The answer to a save was lost (or it was sent while the tab was being
    hidden, which gets none): nobody else saved since, so the same page is
    not refused. After someone else's save it is."""
    owner, image_id = _setup(dataset_directory, "ver_lost")
    assert _save(owner, image_id, [], version=0, page="one", metadata={"n": 1}).status_code == 200
    r = _save(owner, image_id, [], version=0, page="one", metadata={"n": 2})
    assert r.status_code == 200 and r.get_json()["version"] == 2
    assert _save(owner, image_id, [], version=2, page="two", metadata={"n": 3}).status_code == 200
    assert _save(owner, image_id, [], version=2, page="one", metadata={"n": 4}).status_code == 409


def test_a_page_from_before_the_update_is_told_to_reload(dataset_directory):
    """It does not know versions and would send its whole old copy."""
    owner, image_id = _setup(dataset_directory, "ver_old")
    r = _save(owner, image_id, [], metadata={"n": 1})
    assert r.status_code == 409 and r.get_json()["code"] == "version"
    assert "重新整理" in r.get_json()["message"] and "reload" in r.get_json()["message"].lower()


def test_saving_only_tool_settings_is_not_a_new_version(dataset_directory):
    owner, image_id = _setup(dataset_directory, "ver_prefs")
    r = _save(owner, image_id, [], version=0)
    assert r.status_code == 200 and r.get_json()["version"] == 0


# ---- d. the other pages are told what was saved

def test_other_pages_get_what_was_saved_with_its_version(dataset_directory):
    owner, image_id = _setup(dataset_directory, "ver_live")
    data = _load(owner, image_id)
    cat = data["categories"][0]["id"]
    ann = _annotation(owner, image_id, cat)
    other = _annotation(owner, image_id, cat, box=(60, 20, 30, 30))
    version = _load(owner, image_id)["image"]["version"]
    with _sockets(owner, owner) as (one, two):
        for s in (one, two):
            got = s.emit("annotating", {"image_id": image_id, "active": True}, callback=True)
            assert got["you"] is True and got["version"] == version
        two.get_received()
        r = _save(owner, image_id, [{"id": cat, "color": "#00ff00", "annotations": [
            {"id": ann, "isbbox": True, "metadata": {"name": "n"}, "keypoints": [7, 8, 2]}]}], version=version, page="one")
        assert r.status_code == 200, r.data
        told = [m["args"][0] for m in two.get_received() if m["name"] == "image_saved"]
        assert len(told) == 1
        told = told[0]
        assert told["image_id"] == image_id and told["version"] == version + 1 and told["page"] == "one"
        assert [a["id"] for a in told["annotations"]] == [ann] and other not in [a["id"] for a in told["annotations"]]
        assert told["annotations"][0]["keypoints"] == [7, 8, 2]
        assert told["annotations"][0]["metadata"] == {"name": "n"}
        assert told["categories"] == [{"id": cat, "color": "#00ff00"}]
        # and after a dropped connection the page learns the version it missed
        got = two.emit("edit_lock_touch", {"image_id": image_id}, callback=True)
        assert got["version"] == version + 1
