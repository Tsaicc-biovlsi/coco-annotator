from flask_restx import Namespace, Resource, reqparse
from flask_login import login_required, current_user

from ..util import query_util, interrupted, task_cleanup
from database import TaskModel, DatasetModel


api = Namespace('tasks', description='Task related operations')


def _task(task_id):
    """A task this user may see: any with Tasks page access, else their own."""
    query = TaskModel.objects(id=task_id)
    if not current_user.can_page('tasks'):
        query = query.filter(creator=current_user.username)
    return query.first()


FIELDS = (
    'group', 'id', 'name', 'completed', 'progress',
    'priority', 'creator', 'desciption', 'errors',
    'warnings', 'failed', 'start_date', 'end_date', 'dataset_id',
    'status', 'metadata'
)
# finished tasks sent at once; older ones are asked for with ?before=<id>
RECENT = 200
MOST = 1000

list_args = reqparse.RequestParser()
list_args.add_argument('limit', type=int, location='args', default=RECENT)
list_args.add_argument('before', type=int, location='args')


def _visible():
    """The tasks this user may see."""
    query = TaskModel.objects
    if not current_user.can_page('tasks'):
        query = query.filter(creator=current_user.username)
    return query


def _rows(docs):
    """Tasks as the pages get them."""
    docs = list(docs)
    # INTERRUPTED: cut off by a restart of the website; some can be continued
    can_resume = {t.id for t in docs if interrupted.resumable(t)}
    names = {d.id: d.name for d in DatasetModel.objects(
        id__in=list({t.dataset_id for t in docs if t.dataset_id})).only('id', 'name')}
    tasks = []
    for doc in docs:
        t = {k: v for k, v in query_util.fix_ids(doc).items() if k in FIELDS}
        t.pop('metadata', None)
        t['resumable'] = doc.id in can_resume
        if doc.dataset_id in names:
            t['dataset_name'] = names[doc.dataset_id]
        tasks.append(t)
    return tasks


@api.route('/')
class Task(Resource):
    @api.expect(list_args)
    @login_required
    def get(self):
        """ Tasks, newest first (only your own without access to the Tasks
        page): every task that has not finished, and the newest `limit`
        finished ones. `before`: only finished ones older than that id. """
        args = list_args.parse_args()
        limit = max(1, min(args.get('limit') or RECENT, MOST))
        # (records of long-finished tasks are dropped with the trash cleanup)
        from ..util import trash
        trash.purge_expired()

        finished = _visible().filter(completed=True)
        if args.get('before') is not None:
            return _rows(finished.filter(id__lt=args['before']).order_by('-id').limit(limit).only(*FIELDS))
        unfinished = _visible().filter(completed__ne=True).order_by('-id').only(*FIELDS)
        return _rows(list(unfinished) + list(finished.order_by('-id').limit(limit).only(*FIELDS)))


@api.route('/summary')
class TasksSummary(Resource):
    @login_required
    def get(self):
        """ How many tasks there are (counted, not loaded) """
        from mongoengine import Q
        query = _visible()
        done = query.filter(completed=True).count()
        halted = query.filter(completed__ne=True, status=interrupted.INTERRUPTED).count()
        total = query.count()
        problems = query.filter(Q(errors__gt=0) | Q(failed=True)
                                | (Q(completed__ne=True) & Q(status=interrupted.INTERRUPTED))).count()
        return {
            'total': total, 'done': done, 'interrupted': halted, 'running': total - done - halted,
            'problems': problems, 'groups': sorted(g for g in query.distinct('group') if g),
            'keep_days': task_cleanup.days(),
        }


@api.route('/completed')
class TasksCompleted(Resource):
    @login_required
    def delete(self):
        """ Removes the finished tasks you can see (with their logs) """
        query = TaskModel.objects(completed=True)
        if not current_user.can_page('tasks'):
            query = query.filter(creator=current_user.username)
        n = query.count()
        query.delete()
        if n:
            from ..util import activity
            activity.record('task_clear', current_user, counts={'items': n})
        return {"success": True, "deleted": n}


@api.route('/<int:task_id>')
class TaskId(Resource):
    @login_required
    def get(self, task_id):
        """ One task (pages waiting for a task ask for it alone) """
        task = _task(task_id)
        if task is None:
            return {"message": "Invalid task id"}, 404
        return _rows([task])[0]

    @login_required
    def delete(self, task_id):
        """ Deletes task """
        task = _task(task_id)

        if task is None:
            return {"message": "Invalid task id"}, 400

        # (an interrupted one will never complete: it can go too)
        if not task.completed and task.status != interrupted.INTERRUPTED:
            return {"message": "Task is not completed"}, 400

        name = task.name
        task.delete()
        from ..util import activity
        activity.record('task_delete', current_user, detail={'name': name, 'task': task_id}, text=name)
        return {"success": True}


@api.route('/<int:task_id>/resume')
class TaskResume(Resource):
    @login_required
    def post(self, task_id):
        """ Goes on with a whole-dataset pre-annotation the website's restart
        interrupted; images it had already done are skipped """
        task = _task(task_id)
        if task is None:
            return {"message": "Invalid task id"}, 400
        if not interrupted.resumable(task):
            return {"message": "This task cannot be continued", "code": "not_resumable"}, 400

        dataset = current_user.editable_datasets.filter(id=task.dataset_id, deleted=False).first()
        if dataset is None or not current_user.can_edit(dataset):
            return {"message": "You do not have permission to edit this dataset"}, 403
        from .models import _check_model
        error = _check_model(task.metadata['run']['model'])
        if error:
            return error

        from ..sockets import socketio
        from ..util import preannotate
        started = preannotate.resume_dataset(
            task, user=current_user._get_current_object(), socket=socketio,
            create_missing=bool(task.metadata['run'].get('create_missing'))
            and current_user.has_perm('create_categories'))
        if not started:
            return {"message": "This task is already running again", "code": "not_resumable"}, 400
        return {"success": True, "id": task.id}


@api.route('/<int:task_id>/logs')
class TaskLogs(Resource):
    @login_required
    def get(self, task_id):
        """ The task's log lines """
        task = _task(task_id)
        if task is None:
            return {"message": "Invalid task id"}, 400

        return {'logs': task.logs}
