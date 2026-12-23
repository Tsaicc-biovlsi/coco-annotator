"""The versions of Ultralytics and PyTorch that train here.

This server's are pinned in requirements-sam.txt, and the other training
servers' default image (docker-compose.worker.yml) is the Ultralytics image
of the same version: models trained on one continue and evaluate the same
way on the other. Each trainer reports what it really runs; the training
page warns when one differs from the site's.
"""
import os
import re
from importlib import metadata

PINNED = ("ultralytics", "torch", "torchvision")


def installed(package="ultralytics"):
    """The installed version of a package, without importing it (None: not installed)."""
    try:
        return metadata.version(package)
    except metadata.PackageNotFoundError:
        return None


def pinned(requirements=None):
    """{package: version} of the exact pins in requirements-sam.txt."""
    requirements = requirements or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                                "requirements-sam.txt")
    found = {}
    try:
        with open(requirements, encoding="utf-8") as fp:
            for line in fp:
                m = re.match(r"\s*([A-Za-z0-9_.-]+)==([^\s#;]+)", line)
                if m and m.group(1).lower() in PINNED:
                    found[m.group(1).lower()] = m.group(2)
    except OSError:
        pass
    return found


def plain(version):
    """A version without its build tag (2.14.1+cu130 -> 2.14.1)."""
    return str(version or "").split("+", 1)[0].strip()


def site_version(trainers=()):
    """The Ultralytics version of this site: the one installed here, or (a
    site built without it) the one its own trainer reports."""
    here = installed("ultralytics")
    if here:
        return here
    for t in trainers:
        if (t.get("kind") or "local") == "local" and t.get("version"):
            return t["version"]
    return None


def differs(version, site):
    """Whether a trainer's Ultralytics is another version than the site's
    (unknown on either side: no)."""
    return bool(version and site and plain(version) != plain(site))
