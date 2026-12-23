"""Records of tasks that finished long ago are dropped.

A task's record (its progress and log lines) is only of use for a while;
kept for ever, the Tasks page loads thousands of them. After TASK_DAYS days
(90; 0: never) a record goes when the task

  * finished (also when it failed), or
  * was interrupted by a restart and cannot be continued.

Kept whatever their age: tasks still running or waiting, and interrupted
ones that can be continued from the Tasks page.

Only the record goes. What the task made stays, and so does everything that
refers to the task by number: annotations and frames keep their
``import_task`` (the activity log takes an import back with it), activity
lines keep their ``task_id``, and numbers are never used again (the counter
lives outside the task records).

Runs with the trash cleanup (trash.purge_expired).
"""
import datetime
import logging

from mongoengine import Q

from config import Config
from database import TaskModel
from . import interrupted

logger = logging.getLogger('gunicorn.error')


def days():
    return max(0, int(Config.TASK_DAYS or 0))


def _now():
    return datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)


def expired(now=None):
    """The ids of the records to drop."""
    keep = days()
    if not keep:
        return []
    limit = (now or _now()) - datetime.timedelta(days=keep)
    # when it ended; a record from before that was kept: when it started
    old = Q(end_date__lt=limit) | (Q(end_date=None) & Q(start_date__lt=limit))
    ids = [t['_id'] for t in TaskModel.objects(Q(completed=True) & old).only('id').as_pymongo()]
    halted = TaskModel.objects(Q(completed__ne=True) & Q(status=interrupted.INTERRUPTED) & old)
    ids += [t.id for t in halted.only('id', 'group', 'status', 'completed', 'metadata')
            if not interrupted.resumable(t)]
    return ids


def expire(now=None):
    """Drop them; returns how many."""
    ids = expired(now)
    if not ids:
        return 0
    # (completed / interrupted again in the query: never one that has just been continued)
    n = TaskModel.objects(Q(id__in=ids) & (Q(completed=True) | Q(status=interrupted.INTERRUPTED))).delete()
    if n:
        logger.info(f"Tasks: dropped the records of {n} tasks that ended more than {days()} days ago")
    return n
