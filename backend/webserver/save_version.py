"""The version of an image's annotations: up by one with every save.

A page sends the version it loaded with each save. When the image is at
another one by then, some other page (another tab of the same person too)
has saved since, and the save is refused: what this page shows is older. The
pages that have the image open are told what each save wrote (the
``image_saved`` socket event) and move on to the new version with it, so they
are not refused for a save they already show.

The page that saved last is remembered: when the answer to its save never
arrived (a dropped connection, a tab saving as it is hidden) it still has
the version from before, and nobody else has saved in between.
"""
from mongoengine import Q

from database import ImageModel


def current(image_id):
    image = ImageModel.objects(id=image_id).only('version').first()
    return int(image.version or 0) if image else 0


def state(image_id):
    """The version and the page that made it, for a page that asks."""
    image = ImageModel.objects(id=image_id).only('version', 'version_page').first()
    return {'version': int(image.version or 0) if image else 0,
            'version_page': (image.version_page or '') if image else ''}


def _number(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def claim(image_id, version, page=None):
    """Take the next version for a save by a page that has ``version``.
    Returns it, or None when the page's copy is out of date (or it does not
    know versions). One atomic step: of two saves at once only one gets it."""
    version = _number(version)
    if version is None:
        return None
    page = str(page or '')[:64]
    same = Q(version=version)
    if version == 0:
        same = same | Q(version=None)  # images from before versions
    if page:
        same = same | (Q(version_page=page) & Q(version__gt=version))
    image = ImageModel.objects(Q(id=image_id) & same).only('version').modify(
        new=True, inc__version=1, set__version_page=page)
    return int(image.version) if image else None
