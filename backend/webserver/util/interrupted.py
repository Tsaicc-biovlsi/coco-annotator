"""Tasks that ran inside the web server and were cut off when it restarted.

Pre-annotating a whole dataset and importing a video run in a thread of the
web server itself: a restart ends them without a word, and their task would
say "running" for ever. When the server starts, such tasks are marked
INTERRUPTED. Tasks run by the Celery worker (scans, imports, exports) are a
different process, which may well be still at work: they are left alone (the
worker marks its own when it starts, workers/interrupted.py).
"""
import logging

from database import TaskModel

logger = logging.getLogger('gunicorn.error')

INTERRUPTED = TaskModel.INTERRUPTED
PREANNOTATION_GROUP = "Model Pre-annotation"
VIDEO_GROUP = "Video Import"
# the task groups that run in a thread of the web server
IN_PROCESS_GROUPS = (PREANNOTATION_GROUP, VIDEO_GROUP)

MESSAGE = ("Interrupted: the website restarted while this task was running, so it stopped here. "
           "What it had already done is kept.")


def _note(task):
    if task.group == PREANNOTATION_GROUP and resumable(task):
        return MESSAGE + " It can be continued from the Tasks page: images already done are skipped."
    return MESSAGE


def mark_interrupted():
    """Called once when the web server starts. Returns the ids marked."""
    marked = TaskModel.mark_interrupted(IN_PROCESS_GROUPS, ("PENDING", "PROGRESS"), _note)
    if marked:
        logger.warning(f"Marked {len(marked)} task(s) interrupted by the restart: {marked}")
    return marked


def resumable(task):
    """An interrupted pre-annotation whose settings were kept with the task."""
    return (task.group == PREANNOTATION_GROUP and task.status == INTERRUPTED
            and not task.completed and bool((task.metadata or {}).get('run', {}).get('model')))
