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


def test_a_hidden_tab_keeps_the_lock_until_really_idle(dataset_directory):
    """Switching to another tab stops the time but not the lock; the lock
    goes once the page says it has been idle, or is left."""
    from database import ImageModel
    from webserver import edit_lock
    owner, ds, image_id = _setup(dataset_directory, "lock_h")
    member = _login("lock_hmem")
    with _sockets(owner, member) as (s_owner, s_member):
        s_owner.emit("annotating", {"image_id": image_id, "active": True}, callback=True)
        s_member.emit("annotating", {"image_id": image_id, "active": True}, callback=True)
        s_member.get_received()

        # the tab is hidden: time and presence stop, the lock stays
        s_owner.emit("annotating", {"image_id": image_id, "active": False, "idle": True, "keep_lock": True})
        image = ImageModel.objects(id=image_id).first()
        assert "lock_hown" not in image.annotating
        assert len([e for e in image.events if e.user == "lock_hown"]) == 1
        assert edit_lock.holder(image_id) == "lock_hown"
        assert [m for m in s_member.get_received() if m["name"] == "edit_lock"] == []
        assert _save(member, image_id).status_code == 409
        assert _save(owner, image_id).status_code == 200

        # back within the idle time: still ours, the time runs again
        got = s_owner.emit("annotating", {"image_id": image_id, "active": True}, callback=True)
        assert got["you"] is True
        assert "lock_hown" in ImageModel.objects(id=image_id).first().annotating

        # hidden again, and this time idle for the idle time: released, others told
        s_owner.emit("annotating", {"image_id": image_id, "active": False, "idle": True, "keep_lock": True})
        s_member.get_received()
        got = s_owner.emit("edit_lock_release", {"image_id": image_id}, callback=True)
        assert got["holder"] is None
        assert edit_lock.holder(image_id) is None
        told = [m for m in s_member.get_received() if m["name"] == "edit_lock"]
        assert told and told[-1]["args"][0]["holder"] is None
        assert len([e for e in ImageModel.objects(id=image_id).first().events if e.user == "lock_hown"]) == 2

        # the other one takes over
        got = s_member.emit("annotating", {"image_id": image_id, "active": True, "force": False}, callback=True)
        assert got["you"] is True
        # and a late release from the first page does not take it away
        s_owner.emit("edit_lock_release", {"image_id": image_id}, callback=True)
        assert edit_lock.holder(image_id) == "lock_hmem"
        s_member.emit("annotating", {"image_id": image_id, "active": False})
        s_owner.emit("annotating", {"image_id": image_id, "active": False})
    assert edit_lock.holder(image_id) is None


def test_a_kept_lock_goes_when_the_page_is_left_or_closed(dataset_directory):
    from webserver import edit_lock
    owner, ds, image_id = _setup(dataset_directory, "lock_i")
    with _sockets(owner) as (s,):
        # leaving the image (another image, another page)
        s.emit("annotating", {"image_id": image_id, "active": True}, callback=True)
        s.emit("annotating", {"image_id": image_id, "active": False, "idle": True, "keep_lock": True})
        assert edit_lock.holder(image_id) == "lock_iown"
        s.emit("annotating", {"image_id": image_id, "active": False})
        assert edit_lock.holder(image_id) is None

        # closing the hidden tab
        s.emit("annotating", {"image_id": image_id, "active": True}, callback=True)
        s.emit("annotating", {"image_id": image_id, "active": False, "idle": True, "keep_lock": True})
        assert edit_lock.holder(image_id) == "lock_iown"
        s.disconnect()
    assert edit_lock.holder(image_id) is None


def test_going_idle_in_a_visible_tab_still_releases_the_lock(dataset_directory):
    from webserver import edit_lock
    owner, ds, image_id = _setup(dataset_directory, "lock_j")
    with _sockets(owner) as (s,):
        s.emit("annotating", {"image_id": image_id, "active": True}, callback=True)
        s.emit("annotating", {"image_id": image_id, "active": False, "idle": True, "idle_ms": 180000})
        assert edit_lock.holder(image_id) is None


def test_a_refused_save_names_the_editor_and_stores_nothing(dataset_directory):
    """What the page needs to say who is editing and go read-only, and the
    refused edits must not reach the image."""
    from database import AnnotationModel
    from webserver import edit_lock
    owner, ds, image_id = _setup(dataset_directory, "lock_k")
    member = _login("lock_kmem")
    category = owner.get(f"/api/annotator/data/{image_id}").get_json()["categories"][0]
    r = owner.post("/api/annotation/", json={"image_id": image_id, "category_id": category["id"]})
    assert r.status_code == 200, r.data
    annotation_id = r.get_json()["id"]
    assert edit_lock.acquire(image_id, "lock_kown")[0]

    body = {"image": {"id": image_id, "version": 0}, "dataset": {}, "categories": [{
        "id": category["id"], "name": category["name"],
        "annotations": [{"id": annotation_id, "bbox": [1, 2, 30, 20], "area": 600,
                         "segmentation": [[1, 2, 31, 2, 31, 22, 1, 22]], "metadata": {"note": "mine"}}]}]}
    r = member.post("/api/annotator/data", json=body)
    assert r.status_code == 409
    answer = r.get_json()
    assert answer["success"] is False and answer["locked_by"] == "lock_kown"
    assert "lock_kown" in answer["message"]
    stored = AnnotationModel.objects(id=annotation_id).first()
    assert not stored.segmentation and (stored.metadata or {}).get("note") != "mine"
    # however often it is tried
    assert member.post("/api/annotator/data", json=body).status_code == 409
    assert edit_lock.holder(image_id) == "lock_kown"
    edit_lock.release(image_id, "lock_kown")


def test_taking_over_after_the_editor_left_gets_their_saved_work(dataset_directory):
    """What the page relies on when it goes from read-only to editing: it is
    told it is read-only, then that the image is free, then that the lock is
    its own, and loading the image again gives what the editor saved (so the
    page does not save its older copy over it)."""
    from webserver import edit_lock
    owner, ds, image_id = _setup(dataset_directory, "lock_l")
    member = _login("lock_lmem")
    category = owner.get(f"/api/annotator/data/{image_id}").get_json()["categories"][0]
    r = owner.post("/api/annotation/", json={"image_id": image_id, "category_id": category["id"]})
    annotation_id = r.get_json()["id"]

    def body(note):
        return {"image": {"id": image_id, "version": 0}, "dataset": {}, "categories": [{
            "id": category["id"], "name": category["name"],
            "annotations": [{"id": annotation_id, "metadata": {"note": note}}]}]}

    def note_of(client):
        data = client.get(f"/api/annotator/data/{image_id}").get_json()
        return data["categories"][0]["annotations"][0]["metadata"].get("note")

    with _sockets(owner, member) as (s_owner, s_member):
        assert s_owner.emit("annotating", {"image_id": image_id, "active": True}, callback=True)["you"] is True
        got = s_member.emit("annotating", {"image_id": image_id, "active": True}, callback=True)
        assert got["you"] is False and got["holder"] == "lock_lown" and got["can_force"] is False
        stale_copy = body("the member's older copy")

        assert owner.post("/api/annotator/data", json=body("the editor's work")).status_code == 200
        assert member.post("/api/annotator/data", json=stale_copy).status_code == 409
        s_member.get_received()
        s_owner.emit("annotating", {"image_id": image_id, "active": False})
        told = [m for m in s_member.get_received() if m["name"] == "edit_lock"]
        assert told and told[-1]["args"][0]["holder"] is None

        got = s_member.emit("annotating", {"image_id": image_id, "active": True}, callback=True)
        assert got["you"] is True and got["holder"] == "lock_lmem"
        assert note_of(member) == "the editor's work"
        s_member.emit("annotating", {"image_id": image_id, "active": False})
    assert edit_lock.holder(image_id) is None


# ------------------------------------------- review while someone edits

def _review(client, image_id, action, **body):
    return client.post(f"/api/review/image/{image_id}", json={"action": action, **body})


def _status(image_id):
    from database import ImageModel
    return ImageModel.objects(id=image_id).first().status or "unlabeled"


def test_nobody_else_changes_the_review_while_someone_edits(dataset_directory):
    from webserver import edit_lock
    owner, ds, image_id = _setup(dataset_directory, "lock_r")
    member = _login("lock_rmem")
    assert edit_lock.acquire(image_id, "lock_rmem")[0]

    # the owner (a reviewer) can neither approve, reject, submit nor reopen it
    for action in ("approve", "reject", "submit", "reopen"):
        r = _review(owner, image_id, action, note="x")
        assert r.status_code == 409, (action, r.data)
        body = r.get_json()
        assert body["locked_by"] == "lock_rmem" and body["code"] == "locked"
    assert _status(image_id) == "unlabeled"

    # whoever holds the lock is not held back
    r = _review(member, image_id, "submit")
    assert r.status_code == 200 and r.get_json()["count"] == 1
    assert _status(image_id) == "labeled"

    # the editor left: the reviewer can decide
    edit_lock.release(image_id, "lock_rmem")
    r = _review(owner, image_id, "approve")
    assert r.status_code == 200 and r.get_json()["locked"] == []
    assert _status(image_id) == "approved"


def test_the_holder_reviews_their_own_image(dataset_directory):
    from webserver import edit_lock
    owner, ds, image_id = _setup(dataset_directory, "lock_s")
    assert edit_lock.acquire(image_id, "lock_sown")[0]
    assert _review(owner, image_id, "submit").status_code == 200
    assert _review(owner, image_id, "reject", note="again").status_code == 200
    assert _status(image_id) == "rejected"
    edit_lock.release(image_id, "lock_sown")


def test_an_abandoned_lock_does_not_hold_reviews_back(dataset_directory):
    """A lock its holder left without a word (a crash) is not "editing"."""
    from database import ImageModel
    from webserver import edit_lock
    owner, ds, image_id = _setup(dataset_directory, "lock_t")
    _login("lock_tmem")
    ImageModel.objects(id=image_id).update(set__status="labeled")
    assert edit_lock.acquire(image_id, "lock_tmem")[0]
    _age_lock(image_id, 14)
    assert edit_lock.held_by_other(image_id, "lock_town") == "lock_tmem"
    assert _review(owner, image_id, "approve").status_code == 409
    _age_lock(image_id, 16)
    assert edit_lock.held_by_other(image_id, "lock_town") is None
    assert edit_lock.held_by_other(image_id, "lock_tmem") is None
    assert _review(owner, image_id, "approve").status_code == 200
    assert _status(image_id) == "approved"
    edit_lock.release(image_id, "lock_tmem")


def test_approving_many_skips_the_ones_being_edited(dataset_directory):
    from PIL import Image
    from database import ImageModel
    from webserver import edit_lock
    owner, ds, first = _setup(dataset_directory, "lock_u")
    _login("lock_umem")
    Image.new("RGB", (64, 48), (90, 80, 20)).save(os.path.join(dataset_directory, "lock_u", "p1.jpg"))
    assert owner.get(f"/api/dataset/{ds}/scan").status_code == 200
    ids = sorted(i.id for i in ImageModel.objects(dataset_id=ds, deleted=False))
    assert len(ids) == 2
    ImageModel.objects(id__in=ids).update(set__status="labeled")
    assert edit_lock.acquire(ids[1], "lock_umem")[0]

    r = _review(owner, ids[0], "approve", image_ids=ids)
    body = r.get_json()
    assert r.status_code == 200 and body["count"] == 1
    assert [(x["id"], x["locked_by"]) for x in body["locked"]] == [(ids[1], "lock_umem")]
    assert _status(ids[0]) == "approved" and _status(ids[1]) == "labeled"
    edit_lock.release(ids[1], "lock_umem")


# ------------------------------------------- the lock's generation

def test_generation_goes_up_only_when_the_lock_changes_hands(dataset_directory):
    from webserver import edit_lock
    owner, ds, image_id = _setup(dataset_directory, "lock_v")
    start = edit_lock.generation(image_id)
    assert edit_lock.acquire(image_id, "lock_vown")[0]
    mine = edit_lock.generation(image_id)
    assert mine == start + 1
    # the same person again (another tab, back from idle, a renewal, a refused attempt)
    edit_lock.acquire(image_id, "lock_vown")
    edit_lock.touch(image_id, "lock_vown")
    assert not edit_lock.acquire(image_id, "lock_vmem")[0]
    edit_lock.release(image_id, "lock_vown")
    edit_lock.acquire(image_id, "lock_vown")
    assert edit_lock.generation(image_id) == mine
    # someone else had it in between
    edit_lock.release(image_id, "lock_vown")
    assert edit_lock.acquire(image_id, "lock_vmem")[0]
    edit_lock.release(image_id, "lock_vmem")
    assert edit_lock.acquire(image_id, "lock_vown")[0]
    assert edit_lock.generation(image_id) == mine + 2
    # a forced take-over is a change of hands too
    assert edit_lock.acquire(image_id, "lock_vmem", force=True)[0]
    assert edit_lock.generation(image_id) == mine + 3
    edit_lock.release(image_id, "lock_vmem")


def test_reconnecting_tells_whether_someone_else_edited_meanwhile(dataset_directory):
    """A page whose connection dropped asks again when it is back: the same
    generation means nobody else had the lock; another one, that the
    annotations must be loaded again."""
    from webserver import edit_lock
    owner, ds, image_id = _setup(dataset_directory, "lock_w")
    member = _login("lock_wmem")

    with _sockets(owner) as (s_owner,):
        first = s_owner.emit("annotating", {"image_id": image_id, "active": True}, callback=True)
        assert first["you"] is True and isinstance(first["gen"], int)
        assert s_owner.emit("edit_lock_touch", {"image_id": image_id}, callback=True)["gen"] == first["gen"]
        s_owner.disconnect()                       # the connection drops: the lock goes
    assert edit_lock.holder(image_id) is None

    # back before anyone else came: the same generation, the page goes on
    with _sockets(owner) as (s_owner,):
        again = s_owner.emit("annotating", {"image_id": image_id, "active": True}, callback=True)
        assert again["you"] is True and again["gen"] == first["gen"]
        s_owner.disconnect()

    # someone else edits while the first page is away
    with _sockets(member) as (s_member,):
        theirs = s_member.emit("annotating", {"image_id": image_id, "active": True}, callback=True)
        assert theirs["you"] is True and theirs["gen"] == first["gen"] + 1
        # (the first page comes back while they are at it: read-only, and it knows)
        with _sockets(owner) as (s_owner,):
            got = s_owner.emit("annotating", {"image_id": image_id, "active": True}, callback=True)
            assert got["you"] is False and got["holder"] == "lock_wmem" and got["gen"] == theirs["gen"]
            s_owner.disconnect()
        s_member.emit("annotating", {"image_id": image_id, "active": False})

    # back after they left: the lock is ours again, but not the same generation
    with _sockets(owner) as (s_owner,):
        back = s_owner.emit("annotating", {"image_id": image_id, "active": True}, callback=True)
        assert back["you"] is True and back["gen"] == first["gen"] + 2
        s_owner.emit("annotating", {"image_id": image_id, "active": False})


def test_everyone_on_the_image_is_told_the_generation(dataset_directory):
    owner, ds, image_id = _setup(dataset_directory, "lock_x")
    member = _login("lock_xmem")
    with _sockets(owner, member) as (s_owner, s_member):
        s_member.emit("annotating", {"image_id": image_id, "active": True}, callback=True)
        s_member.get_received()
        s_member.emit("annotating", {"image_id": image_id, "active": False, "idle": True})
        got = s_owner.emit("annotating", {"image_id": image_id, "active": True}, callback=True)
        told = [m["args"][0] for m in s_member.get_received() if m["name"] == "edit_lock"]
        assert told and told[-1]["holder"] == "lock_xown" and told[-1]["gen"] == got["gen"]
        s_owner.emit("annotating", {"image_id": image_id, "active": False})
        s_member.emit("annotating", {"image_id": image_id, "active": False})
