"""Tasks that ran inside the web server and were cut off when it restarted.

Pre-annotating a whole dataset and importing a video run in a thread of the
web server itself: a restart ends them without a word, and their task would
say "running" for ever. When the server starts, such tasks are marked
INTERRUPTED. Tasks run by the Celery worker (scans, imports, exports) are a
different process, which may well be still at work: they are left alone.
"""
import datetime
import logging

from database import TaskModel

logger = logging.getLogger('gunicorn.error')

INTERRUPTED = "INTERRUPTED"
PREANNOTATION_GROUP = "Model Pre-annotation"
VIDEO_GROUP = "Video Import"
# the task groups that run in a thread of the web server
IN_PROCESS_GROUPS = (PREANNOTATION_GROUP, VIDEO_GROUP)

MESSAGE = ("Interrupted: the website restarted while this task was running, so it stopped here. "
           "What it had already done is kept.")


def mark_interrupted():
    """Called once when the web server starts. Returns the ids marked."""
    marked = []
    stuck = TaskModel.objects(group__in=IN_PROCESS_GROUPS, status__in=("PENDING", "PROGRESS"),
                              completed__ne=True, progress__lt=100)
    for task in stuck:
        now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
        # (the status in the query: never a task something else has just changed)
        changed = TaskModel.objects(id=task.id, status=task.status, completed__ne=True).update(
            set__status=INTERRUPTED, set__end_date=now)
        if not changed:
            continue
        task.status = INTERRUPTED
        note = MESSAGE
        if task.group == PREANNOTATION_GROUP and resumable(task):
            note += " It can be continued from the Tasks page: images already done are skipped."
        task.warning(note)
        marked.append(task.id)
    if marked:
        logger.warning(f"Marked {len(marked)} task(s) interrupted by the restart: {marked}")
    return marked


def resumable(task):
    """An interrupted pre-annotation whose settings were kept with the task."""
    return (task.group == PREANNOTATION_GROUP and task.status == INTERRUPTED
            and not task.completed and bool((task.metadata or {}).get('run', {}).get('model')))
