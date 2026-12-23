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


def _age_lock(image_id, minutes):
    """As if the lock had last been renewed this long ago."""
    import datetime
    from database import ImageModel
    at = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None) - datetime.timedelta(minutes=minutes)
    ImageModel.objects(id=image_id).update(set__edit_lock_at=at)


def _lock_age_seconds(image_id):
    import datetime
    from database import ImageModel
    at = ImageModel.objects(id=image_id).first().edit_lock_at
    return (datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None) - at).total_seconds()


def _sockets(*clients):
    """Socket.IO test clients for logged-in test clients (no message queue)."""
    import contextlib
    import socketio as python_socketio
    from webserver import app
    from webserver.sockets import socketio

    @contextlib.contextmanager
    def opened():
        queue_manager = socketio.server.manager
        socketio.server.manager = python_socketio.Manager()
        socketio.server.manager.set_server(socketio.server)
        try:
            yield [socketio.test_client(app, flask_test_client=c) for c in clients]
        finally:
            socketio.server.manager = queue_manager
    return opened()


def test_saving_renews_the_lock_so_long_editing_keeps_it(dataset_directory):
    """Editing for longer than the stale time must not hand the lock to the
    next person who opens the image."""
    from webserver import edit_lock
    owner, ds, image_id = _setup(dataset_directory, "lock_c")
    _login("lock_cmem")
    assert edit_lock.acquire(image_id, "lock_cown")[0]

    # 14 minutes in, a save; 14 minutes later another: 28 minutes of editing
    for _ in range(2):
        _age_lock(image_id, 14)
        assert _save(owner, image_id).status_code == 200
        assert _lock_age_seconds(image_id) < 5
    acquired, holder = edit_lock.acquire(image_id, "lock_cmem")
    assert not acquired and holder == "lock_cown"

    # only a lock nobody renewed goes
    _age_lock(image_id, 16)
    assert edit_lock.acquire(image_id, "lock_cmem")[0]
    edit_lock.release(image_id, "lock_cmem")


def test_a_save_renews_only_the_savers_own_lock(dataset_directory):
    from webserver import edit_lock
    owner, ds, image_id = _setup(dataset_directory, "lock_d")
    member = _login("lock_dmem")
    assert edit_lock.touch(image_id, "lock_down") is False       # no lock: nothing to renew
    assert edit_lock.acquire(image_id, "lock_down")[0]
    _age_lock(image_id, 10)
    assert _save(member, image_id).status_code == 409             # refused: and it renews nothing
    assert edit_lock.touch(image_id, "lock_dmem") is False
    assert _lock_age_seconds(image_id) > 9 * 60
    edit_lock.release(image_id, "lock_down")


def test_heartbeat_renews_the_lock(dataset_directory):
    from webserver import edit_lock
    owner, ds, image_id = _setup(dataset_directory, "lock_e")
    member = _login("lock_emem")
    with _sockets(owner, member) as (s_owner, s_member):
        got = s_owner.emit("annotating", {"image_id": image_id, "active": True}, callback=True)
        assert got["you"] is True and got["holder"] == "lock_eown"

        _age_lock(image_id, 14)
        got = s_owner.emit("edit_lock_touch", {"image_id": image_id}, callback=True)
        assert got["you"] is True and got["holder"] == "lock_eown"
        assert _lock_age_seconds(image_id) < 5

        # someone else's heartbeat neither renews nor takes it
        _age_lock(image_id, 14)
        got = s_member.emit("edit_lock_touch", {"image_id": image_id}, callback=True)
        assert got["you"] is False and got["holder"] == "lock_eown"
        assert _lock_age_seconds(image_id) > 13 * 60
        assert _save(member, image_id).status_code == 409
        s_owner.emit("annotating", {"image_id": image_id, "active": False})
    assert edit_lock.holder(image_id) is None


def test_heartbeat_takes_the_lock_back_after_a_server_restart(dataset_directory):
    """A restart clears every lock; the page still being worked on gets its
    own back with its next heartbeat, and the others are told."""
    from database import ImageModel
    from webserver import edit_lock
    owner, ds, image_id = _setup(dataset_directory, "lock_f")
    member = _login("lock_fmem")
    with _sockets(owner, member) as (s_owner, s_member):
        s_owner.emit("annotating", {"image_id": image_id, "active": True}, callback=True)
        s_member.emit("annotating", {"image_id": image_id, "active": True}, callback=True)
        ImageModel.objects(id=image_id).update(edit_lock_user="", edit_lock_at=None)   # as at start-up
        s_member.get_received()
        got = s_owner.emit("edit_lock_touch", {"image_id": image_id}, callback=True)
        assert got["you"] is True
        assert edit_lock.holder(image_id) == "lock_fown"
        told = [m for m in s_member.get_received() if m["name"] == "edit_lock"]
        assert told and told[-1]["args"][0]["holder"] == "lock_fown"
        # a renewal of a lock already ours tells nobody anything
        s_owner.emit("edit_lock_touch", {"image_id": image_id}, callback=True)
        assert [m for m in s_member.get_received() if m["name"] == "edit_lock"] == []
        s_member.emit("annotating", {"image_id": image_id, "active": False})
        s_owner.emit("annotating", {"image_id": image_id, "active": False})


def test_heartbeat_needs_edit_access(dataset_directory):
    from webserver import edit_lock
    owner, ds, image_id = _setup(dataset_directory, "lock_g")
    stranger = _login("lock_gstranger")
    with _sockets(stranger) as (s,):
        got = s.emit("edit_lock_touch", {"image_id": image_id}, callback=True)
        assert got["you"] is False
        assert not s.emit("edit_lock_touch", {"image_id": "x"}, callback=True)   # nothing to answer
    assert edit_lock.holder(image_id) is None
