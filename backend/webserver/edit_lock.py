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
        return True, username
    return False, holder(image_id)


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
