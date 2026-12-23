"""A scan or an import that fails says so, and why (as exports do), instead of
showing as running for ever."""
import os
import shutil

import pytest

from .test_save_version import _setup


@pytest.fixture
def sent(monkeypatch):
    """What the pages are told about tasks."""
    events = []

    class Socket:
        def emit(self, name, data, **kwargs):
            events.append((name, data))

    from workers.tasks import data, scan
    for module in (data, scan):
        monkeypatch.setattr(module, "create_socket", Socket)
    return events


def _run(function, dataset, *args):
    """As the worker runs it."""
    from database import TaskModel
    task = TaskModel(name=f"{function.__name__} {dataset.name}", group="test", dataset_id=dataset.id)
    task.save()
    with pytest.raises(Exception):  # the worker's own log has it too
        function(task.id, dataset.id, *args)
    return task.id


def _failed(task_id, sent, reason):
    from database import TaskModel
    task = TaskModel.objects(id=task_id).first()
    assert (task.status, task.failed, task.completed, task.progress) == ("FAILURE", True, True, 100), task.logs
    assert task.end_date is not None and task.errors == 1
    assert any("[ERROR]" in line and reason in line for line in task.logs), task.logs
    assert any("Traceback" in line for line in task.logs)
    name, last = sent[-1]
    assert name == "taskProgress" and last["id"] == task_id and last["failed"] is True and last["errors"] == 1
    assert reason in last["message"] and last["progress"] == 100
    # it was never said to be done before that
    assert not [d for _, d in sent[:-1] if d["id"] == task_id and d["progress"] >= 100]
    return task


def test_a_scan_that_fails_says_why(dataset_directory, sent):
    """The dataset's folder is gone (a disk that is not mounted)."""
    _setup(dataset_directory, "fail_scan")
    from database import DatasetModel
    from workers.tasks import scan_dataset
    shutil.rmtree(os.path.join(dataset_directory, "fail_scan"))
    dataset = DatasetModel.objects(name="fail_scan").first()
    _failed(_run(scan_dataset, dataset), sent, "No such file or directory")


def test_an_import_that_fails_says_why(dataset_directory, sent):
    """"keypoints": null, as some tools write it, on the file's last annotation."""
    _setup(dataset_directory, "fail_import")
    from database import DatasetModel
    from workers.tasks import import_annotations
    box = {"image_id": 1, "category_id": 1, "area": 100, "bbox": [1, 1, 10, 10],
           "segmentation": [[1, 1, 11, 1, 11, 11, 1, 11]]}
    coco = {"images": [{"id": 1, "file_name": "p0.jpg"}], "categories": [{"id": 1, "name": "fail_import_a"}],
            "annotations": [{**box, "id": 1}, {**box, "id": 2, "keypoints": None}]}
    dataset = DatasetModel.objects(name="fail_import").first()
    _failed(_run(import_annotations, dataset, coco), sent, "NoneType")
