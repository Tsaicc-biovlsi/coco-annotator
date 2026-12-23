"""Exports, imports and scans that were cut off when the worker stopped.

A task's message leaves the queue when the worker takes it, so one that was
running when the worker ended (a restart, a power cut) never comes back and
its task would say "running" for ever. When a worker starts, before it takes
anything, such tasks are marked INTERRUPTED. PENDING ones are still in the
queue: this worker will do them.

This takes for granted that there is ONE worker container (docker-compose.yml
has one, annotator_workers): a second one that starts would mark what the
first is doing. Before running several, give each task the name of its worker
and mark only those.
"""
import logging
import time

from celery.signals import worker_init

from database import TaskModel

logger = logging.getLogger(__name__)

NOTES = {
    "Annotation Export": "It made no file: export again.",
    "Annotation Import": "What it had already imported is kept: import the file again for the rest "
                         "(annotations already there are not added twice).",
    "Directory Image Scan": "The images it had already found are kept: scan again for the rest.",
}
# after a power cut the database may start later than the worker (each try
# waits up to 30 seconds for it by itself)
TRIES, RETRY_PAUSE = 10, 3


def _note(task):
    return f"Interrupted: the worker restarted while this task was running, so it stopped here. {NOTES[task.group]}"


@worker_init.connect
def mark_interrupted(**_):
    """In the worker's main process, before it takes its first task."""
    for attempt in range(1, TRIES + 1):
        try:
            marked = TaskModel.mark_interrupted(list(NOTES), ("PROGRESS",), _note)
            break
        except Exception as e:
            logger.warning("Could not look for interrupted tasks (%s), try %s of %s", e, attempt, TRIES)
            time.sleep(RETRY_PAUSE)
    else:
        return
    if marked:
        logger.warning("Marked %s task(s) interrupted by the restart: %s", len(marked), marked)
