"""Soft edit lock for one image: one editor at a time, others read-only.

The lock lives on the image document (edit_lock_user / edit_lock_at), so it
holds across web workers and the save endpoint can enforce it. Acquisition
is a conditional update: it only succeeds when the image is unlocked, the
lock is already ours (same user, another tab), or the lock is stale (the
holder vanished without disconnecting cleanly). Idle / leaving / disconnect
release it through the annotating socket events in sockets.py.

While its holder works the lock is kept fresh: every successful save and a
heartbeat from the page (about once a minute while there is input) renew its
time, so however long the editing goes on it never looks abandoned.

Each time the lock goes to someone other than its last holder the image's
"generation" (edit_lock_gen) goes up by one. A page remembers the generation
it got the lock at; when it gets the lock again (after being idle, or after
its connection dropped) and the generation is another one, somebody else has
edited in between and the page must load the annotations again first.
"""
import datetime

from mongoengine import Q

from database import ImageModel

# A lock not renewed for this long is treated as abandoned. Normal release is
# immediate (leave / idle / disconnect); this only covers crashes: a page that
# is being worked on renews it long before.
STALE_AFTER = datetime.timedelta(minutes=15)


def _now():
    return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)


def holder(image_id):
    image = ImageModel.objects(id=image_id).only('edit_lock_user').first()
    return (image.edit_lock_user or None) if image else None


def acquire(image_id, username, force=False):
    """Try to take the edit lock. Returns (acquired, current_holder)."""
    now = _now()
    if force:
        updated = ImageModel.objects(id=image_id).update(
            set__edit_lock_user=username, set__edit_lock_at=now)
    else:
        free = (Q(edit_lock_user=None) | Q(edit_lock_user='')
                | Q(edit_lock_user=username)
                | Q(edit_lock_at__lt=now - STALE_AFTER))
        updated = ImageModel.objects(Q(id=image_id) & free).update(
            set__edit_lock_user=username, set__edit_lock_at=now)
    if updated:
        # someone other than the last holder: a new generation
        ImageModel.objects(id=image_id, edit_lock_last__ne=username).update(
            set__edit_lock_last=username, inc__edit_lock_gen=1)
        return True, username
    return False, holder(image_id)


def generation(image_id):
    """How many times the lock has changed hands (see the top of this file)."""
    image = ImageModel.objects(id=image_id).only('edit_lock_gen').first()
    return int(getattr(image, 'edit_lock_gen', 0) or 0) if image else 0


def held_by_other(image_id, username):
    """Who else is editing the image right now (None: nobody; a lock its
    holder abandoned long ago does not count)."""
    image = ImageModel.objects(id=image_id).only('edit_lock_user', 'edit_lock_at').first()
    return other_holder(image, username)


def other_holder(image, username):
    """held_by_other() for an image already loaded."""
    name = (getattr(image, 'edit_lock_user', None) or None) if image else None
    if not name or name == username:
        return None
    at = getattr(image, 'edit_lock_at', None)
    if at is not None and at < _now() - STALE_AFTER:
        return None
    return name


def release(image_id, username):
    """Release the lock if we hold it. Returns True when it was ours."""
    updated = ImageModel.objects(id=image_id, edit_lock_user=username).update(
        set__edit_lock_user='', set__edit_lock_at=None)
    return bool(updated)


def touch(image_id, username):
    """Renew the lock's time if it is ours (a save, the page's heartbeat).
    Returns True when it was."""
    return bool(ImageModel.objects(id=image_id, edit_lock_user=username).update(
        set__edit_lock_at=_now()))
