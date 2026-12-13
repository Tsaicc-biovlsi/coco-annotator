"""Soft edit lock: one editor per image, others read-only.

The lock is acquired through the annotating socket event; saving through
POST /api/annotator/data is refused (409) for anyone who is not the holder
while the image is locked.
"""
import os

from webserver.util.passwords import hash_password


def _login(username, **fields):
    from database import UserModel
    from webserver import app
    UserModel.objects(username=username).delete()
    UserModel(username=username, password=hash_password("pw"),
              name=username, **fields).save()
    c = app.test_client()
    r = c.post("/api/user/login", json={"username": username, "password": "pw"})
    assert r.status_code == 200, r.data
    return c


def _setup(dataset_directory, name):
    from PIL import Image
    from database import DatasetModel
    owner = _login(name + "own")
    r = owner.post("/api/dataset/", json={"name": name, "categories": [name + "cat"]})
    assert r.status_code == 200, r.data
    ds = r.get_json()["id"]
    DatasetModel.objects(id=ds).update(push__users=name + "mem")
    folder = os.path.join(dataset_directory, name)
    os.makedirs(folder, exist_ok=True)
    Image.new("RGB", (64, 48), (10, 80, 120)).save(os.path.join(folder, "p0.jpg"))
    assert owner.get(f"/api/dataset/{ds}/scan").status_code == 200
    images = owner.get(f"/api/dataset/{ds}/data").get_json()["images"]
    return owner, ds, images[0]["id"]


def _save(client, image_id):
    return client.post("/api/annotator/data", json={
        "image": {"id": image_id}, "dataset": {}, "categories": []})


def test_lock_acquire_readonly_save_refused_and_release(dataset_directory):
    from webserver import edit_lock
    owner, ds, image_id = _setup(dataset_directory, "lock_a")
    member = _login("lock_amem")

    acquired, holder = edit_lock.acquire(image_id, "lock_aown")
    assert acquired and holder == "lock_aown"
    # second user cannot take it, and the same user (another tab) can
    acquired, holder = edit_lock.acquire(image_id, "lock_amem")
    assert not acquired and holder == "lock_aown"
    acquired, _ = edit_lock.acquire(image_id, "lock_aown")
    assert acquired

    # holder may save, the read-only member may not
    assert _save(owner, image_id).status_code == 200
    r = _save(member, image_id)
    assert r.status_code == 409 and r.get_json()["locked_by"] == "lock_aown"

    # release frees it for the member
    assert edit_lock.release(image_id, "lock_aown")
    assert edit_lock.holder(image_id) is None
    acquired, holder = edit_lock.acquire(image_id, "lock_amem")
    assert acquired and holder == "lock_amem"
    assert _save(member, image_id).status_code == 200
    assert _save(owner, image_id).status_code == 409
    edit_lock.release(image_id, "lock_amem")


def test_force_takeover_and_stale_lock(dataset_directory):
    import datetime
    from database import ImageModel
    from webserver import edit_lock
    owner, ds, image_id = _setup(dataset_directory, "lock_b")
    member = _login("lock_bmem")

    assert edit_lock.acquire(image_id, "lock_bmem")[0]
    # force (admin / dataset owner path in sockets) steals the lock
    acquired, holder = edit_lock.acquire(image_id, "lock_bown", force=True)
    assert acquired and holder == "lock_bown"
    assert _save(member, image_id).status_code == 409

    # a stale lock (holder vanished) can be taken without force
    old = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None) \
        - edit_lock.STALE_AFTER - datetime.timedelta(minutes=1)
    ImageModel.objects(id=image_id).update(set__edit_lock_at=old)
    acquired, holder = edit_lock.acquire(image_id, "lock_bmem")
    assert acquired and holder == "lock_bmem"
    edit_lock.release(image_id, "lock_bmem")
