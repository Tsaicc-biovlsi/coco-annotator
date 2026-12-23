"""A task that fails says so, and why, instead of showing as running (or
finished) for ever: on its record, in its log and to the pages that wait."""
import contextlib
import datetime
import traceback


@contextlib.contextmanager
def reported(task, socket, what, kept=None):
    """``what`` failed, if the block does ("Export"); ``kept``: a line for the
    log about what it had done until then. The error goes on to Celery."""
    try:
        yield
    except Exception as e:
        reason = str(e) or type(e).__name__
        task.error(f"{what} failed: {reason}")
        task.info(traceback.format_exc()[-2000:])
        if kept:
            task.info(kept)
        task.update(status="FAILURE", failed=True, completed=True, progress=100,
                    end_date=datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None))
        if socket is not None:
            socket.emit('taskProgress', {'id': task.id, 'progress': 100, 'failed': True,
                                         'message': reason[:300], 'errors': task.errors,
                                         'warnings': task.warnings})
        raise
