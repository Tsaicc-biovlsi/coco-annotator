"""A finished training measured on another export (a new split, new data):
queued here, run by this server's trainer. Needs the "train" permission."""
import csv
import io
import os
import re
import shutil

from flask import Response, send_file
from flask_login import current_user, login_required
from flask_restx import Namespace, Resource, reqparse

from database import DatasetModel, EvalRunModel, EvalSetModel, ExportModel, TrainRunModel
from trainer import evaluate as ev_util
from ..util import activity
from .train import (_allowed, _best, _export_ok, _fitness_weights, _task_of, _trainer_alive, run_visible,
                    trainable_exports, trainers)

api = Namespace('evaluate', description='Measure a finished training on another export')

DONE_STATES = ('done', 'stopped')
ACTIVE = ('queued', 'running')
_PLOT = re.compile(r'^[\w.-]+\.(png|jpe?g)$', re.IGNORECASE)
#: models one evaluation can compare (each is a job on the GPU)
MAX_MODELS = 8
#: file names sent with an evaluation's details (all of them: the download)
PREVIEW_IMAGES = 100

pick_args = reqparse.RequestParser()
pick_args.add_argument('run_ids', type=list, required=True, location='json')
pick_args.add_argument('export_id', type=int, required=True, location='json')
pick_args.add_argument('split', default='val', location='json')
pick_args.add_argument('exclude_seen', type=bool, default=False, location='json')

create_args = pick_args.copy()
create_args.add_argument('weights', default='best', location='json', help='best or last')
create_args.add_argument('imgsz', type=int, location='json')
create_args.add_argument('batch', type=int, default=16, location='json')


def _weights_of(run):
    """Which of the run's weights still exist: best (the models folder), last."""
    out = []
    if run.model_name and os.path.isfile(os.path.join(ev_util.models_dir(), run.model_name)):
        out.append('best')
    if ev_util.has_last(run.id):
        out.append('last')
    return out


def _last_epoch(run):
    """The training's last epoch, as the page compares with it."""
    row = (run.metrics or [{}])[-1]
    return {'epoch': int(row.get('epoch', len(run.metrics or []))),
            'metrics': {k: v for k, v in row.items() if k.startswith('metrics/')}}


def _pick(args):
    """(runs, export, error): finished runs of one task and an export the
    user may use, of that task, with images in that part."""
    try:
        ids = list(dict.fromkeys(int(i) for i in args['run_ids'] or []))
    except (TypeError, ValueError):
        return None, None, 'Invalid training'
    if not ids or len(ids) > MAX_MODELS:
        return None, None, f'Choose 1 to {MAX_MODELS} trainings'
    runs = []
    for run_id in ids:
        run = TrainRunModel.objects(id=run_id).first()
        if run is None or not run_visible(run) or run.status not in DONE_STATES or not _weights_of(run):
            return None, None, 'Invalid training, or it has no trained model'
        runs.append(run)
    if len({r.task for r in runs}) > 1:
        return None, None, 'The trainings are of different tasks'
    task = runs[0].task
    export = ExportModel.objects(id=args['export_id']).first()
    if export is None or not _export_ok(export) or not export.path or not os.path.isfile(export.path):
        return None, None, 'Invalid export'
    if _task_of(export) != task:
        return None, None, f'The model is a {task} model; the export is {_task_of(export)}'
    if args.get('split') not in ev_util.PARTS or not ev_util.export_parts(export.path, task).get(args['split']):
        return None, None, f"The export has no {args.get('split')} images"
    return runs, export, None


def _dataset_names(export):
    names = list(getattr(export, 'dataset_names', None) or [])
    if names:
        return names
    dataset = DatasetModel.objects(id=export.dataset_id).only('name').first()
    return [dataset.name] if dataset else []


def _build(runs, export, split, exclude):
    """The pictures these runs would be evaluated on (trainer.evaluate.build_set)."""
    rows = []
    for run in runs:
        own = ExportModel.objects(id=run.export_id).first()
        path = own.path if own else None
        rows.append({'id': run.id, 'trained': ev_util.trained_on(run.task, path, run.id),
                     'selected': ev_util.selected_on(run.task, path, run.id)})
    return ev_util.build_set(runs[0].task, export.path, split, rows, exclude, _dataset_names(export))


def _visible(evaluation, cache):
    """Its plots show the export's images and it tells about the run."""
    if current_user.is_admin or evaluation.creator == current_user.username:
        return True
    key = (evaluation.run_id, evaluation.export_id)
    if key not in cache:
        run = TrainRunModel.objects(id=evaluation.run_id).first()
        export = ExportModel.objects(id=evaluation.export_id).first()
        cache[key] = bool(run and export and run_visible(run) and _export_ok(export))
    return cache[key]


def _plots(evaluation):
    folder = os.path.join(ev_util.eval_dir(evaluation.id), 'val')
    names = os.listdir(folder) if os.path.isdir(folder) else []
    return sorted(n for n in names if _PLOT.match(n))


@api.route('/options')
class EvalOptions(Resource):

    @login_required
    def get(self):
        """ The finished trainings and the exports to measure them on """
        if not _allowed():
            return {'message': 'No permission to train models'}, 403
        cache, runs = {}, []
        weights = _fitness_weights()
        for r in TrainRunModel.objects(status__in=DONE_STATES).order_by('-id').limit(100):
            available = _weights_of(r)
            if not available or not run_visible(r, cache=cache):
                continue
            params = r.params or {}
            best = _best(r, weights)
            runs.append({'id': r.id, 'name': r.name, 'task': r.task, 'label': params.get('label') or '',
                         'imgsz': params.get('imgsz'), 'export_id': r.export_id,
                         'dataset_names': list(r.dataset_names or []),
                         'ended_at': r.ended_at.isoformat() + 'Z' if r.ended_at else None,
                         'best': best, 'weights': available, 'last_epoch': _last_epoch(r)['epoch']})
        exports = []
        for e in trainable_exports():
            row = ExportModel.objects(id=e['id']).only('path').first()
            e['parts'] = ev_util.export_parts(row.path, e['task'])
            if e['parts']:
                exports.append(e)
        local = [t for t in trainers() if t['kind'] == 'local']
        return {'runs': runs, 'exports': exports,
                'trainer': {'alive': any(t['alive'] for t in local),
                            'training': any(t['alive'] and t['run_id'] for t in local)}}


@api.route('/preview')
class EvalPreview(Resource):

    @api.expect(pick_args)
    @login_required
    def post(self):
        """ How many images of that part the model was trained on """
        if not _allowed():
            return {'message': 'No permission to train models'}, 403
        args = pick_args.parse_args()
        runs, export, error = _pick(args)
        if error:
            return {'message': error}, 400
        built = _build(runs, export, args['split'], bool(args.get('exclude_seen')))
        known = all(built['seen_known'].values())
        earlier = EvalRunModel.objects(export_id=export.id, split='test', status='done').count() if args['split'] == 'test' else 0
        return {'images': built['part_images'], 'evaluated': len(built['members']), 'seen': built['seen_any'], 'known': known,
                'per_run': [{'run_id': r.id, 'name': r.name, 'seen': built['seen'][str(r.id)],
                             'known': built['seen_known'][str(r.id)], 'selection': built['selection'][str(r.id)]}
                            for r in runs],
                'composition': built['composition'], 'earlier_test_runs': earlier}


@api.route('/')
class Evals(Resource):

    @login_required
    def get(self):
        """ Evaluations the user may see, newest first """
        if not _allowed():
            return {'message': 'No permission to train models'}, 403
        cache = {}
        rows = [e for e in EvalRunModel.objects.order_by('-id').limit(100) if _visible(e, cache)]
        return {'evaluations': [e.to_dict() for e in rows]}

    @api.expect(create_args)
    @login_required
    def post(self):
        """ Queue an evaluation """
        if not _allowed():
            return {'message': 'No permission to train models'}, 403
        args = create_args.parse_args()
        runs, export, error = _pick(args)
        if error:
            return {'message': error}, 400
        weights = args.get('weights') or 'best'
        for run in runs:
            if weights not in _weights_of(run):
                return {'message': f'#{run.id} has no {weights}.pt any more'}, 400
        exclude = bool(args.get('exclude_seen'))
        built = _build(runs, export, args['split'], exclude)
        if exclude and not all(built['seen_known'].values()):
            unknown = [str(r.id) for r in runs if not built['seen_known'][str(r.id)]]
            return {'message': f"What #{', #'.join(unknown)} trained on can no longer be read"}, 400
        if not built['members']:
            return {'message': 'Every image of this part was used in training: nothing is left'}, 400
        image_set = EvalSetModel(
            export_id=export.id, split=args['split'], task=runs[0].task, run_ids=[r.id for r in runs], exclude_seen=exclude,
            members=built['members'], instances=built['instances'], fingerprint=built['fingerprint'],
            part_images=built['part_images'], seen=built['seen'], seen_known=built['seen_known'],
            selection=built['selection'], composition=built['composition'])
        image_set.save()
        names = _dataset_names(export)
        imgsz_given = int(args.get('imgsz') or 0)
        batch = max(1, min(int(args.get('batch') or 16), 512))
        weights_table = _fitness_weights()
        created = []
        for run in runs:
            imgsz = imgsz_given or int((run.params or {}).get('imgsz') or 640)
            imgsz = max(32, min(imgsz, 2048)) // 32 * 32
            # compared with the same epoch of the training
            compare = _last_epoch(run) if weights == 'last' else (_best(run, weights_table) or {})
            evaluation = EvalRunModel(
                creator=current_user.username, run_id=run.id, run_name=run.name, model_name=run.model_name,
                task=run.task, train_best={'epoch': compare.get('epoch'), 'metrics': compare.get('metrics') or {}},
                export_id=export.id, dataset_id=export.dataset_id, dataset_names=names, split=args['split'],
                set_id=image_set.id, fingerprint=built['fingerprint'], set_instances=sum(built['instances']),
                images=built['part_images'], seen_images=built['seen'][str(run.id)],
                seen_known=built['seen_known'][str(run.id)], evaluated_images=len(built['members']),
                params={'weights': weights, 'imgsz': imgsz, 'batch': batch, 'exclude_seen': exclude,
                        'common_with': [r.id for r in runs if r.id != run.id]})
            evaluation.save()
            created.append(evaluation)
            activity.record('train', current_user, dataset_id=export.dataset_id,
                            detail={'evaluation': evaluation.id, 'run': run.id, 'export_id': export.id,
                                    'split': args['split'], 'weights': weights, 'images': len(built['members'])},
                            text=f"{run.name} evaluate {args['split']}")
        return {'evaluations': [e.to_dict() for e in created]}


def _get(eval_id):
    evaluation = EvalRunModel.objects(id=eval_id).first()
    return evaluation if evaluation is not None and _visible(evaluation, {}) else None


def _set_of(evaluation):
    return EvalSetModel.objects(id=evaluation.set_id).first() if evaluation.set_id else None


def _spreadsheet_safe(text):
    """A file name must not run as a formula when the CSV is opened."""
    return "'" + text if text[:1] in ('=', '+', '-', '@') else text


def _may_change(evaluation):
    return evaluation.creator == current_user.username or current_user.is_admin


@api.route('/<int:eval_id>')
class Eval(Resource):

    @login_required
    def get(self, eval_id):
        """ One evaluation: its results, plots and output """
        if not _allowed():
            return {'message': 'No permission to train models'}, 403
        evaluation = _get(eval_id)
        if evaluation is None:
            return {'message': 'Invalid evaluation'}, 400
        image_set = _set_of(evaluation)
        out = {**evaluation.to_dict(), 'log_tail': evaluation.log_tail or '', 'plots': _plots(evaluation)}
        if image_set is not None:
            out['image_set'] = {
                'total': len(image_set.members), 'preview': image_set.members[:PREVIEW_IMAGES],
                'composition': dict(image_set.composition or {}),
                'selection': (image_set.selection or {}).get(str(evaluation.run_id), 0)}
        return out

    @login_required
    def delete(self, eval_id):
        """ Remove a finished evaluation and its files """
        if not _allowed():
            return {'message': 'No permission to train models'}, 403
        evaluation = _get(eval_id)
        if evaluation is None:
            return {'message': 'Invalid evaluation'}, 400
        if not _may_change(evaluation):
            return {'message': 'Only its creator or an admin can remove it'}, 403
        if evaluation.status in ACTIVE:
            return {'message': 'Stop it first'}, 400
        shutil.rmtree(ev_util.eval_dir(evaluation.id), ignore_errors=True)
        set_id = evaluation.set_id
        evaluation.delete()
        if set_id and not EvalRunModel.objects(set_id=set_id).count():
            EvalSetModel.objects(id=set_id).delete()
        return {'success': True}


@api.route('/<int:eval_id>/stop')
class EvalStop(Resource):

    @login_required
    def post(self, eval_id):
        """ Cancel a queued evaluation, or stop a running one """
        if not _allowed():
            return {'message': 'No permission to train models'}, 403
        evaluation = _get(eval_id)
        if evaluation is None:
            return {'message': 'Invalid evaluation'}, 400
        if not _may_change(evaluation):
            return {'message': 'Only its creator or an admin can stop it'}, 403
        now = ev_util._now()
        if evaluation.status == 'queued':
            EvalRunModel.objects(id=evaluation.id, status='queued').update_one(set__status='stopped', set__ended_at=now)
        elif evaluation.status == 'running':
            evaluation.update(set__stop_requested=True)
            if not _trainer_alive(evaluation.worker):  # nothing will stop it
                evaluation.update(set__status='stopped', set__ended_at=now, set__error='its trainer was not running')
        return {'success': True}


image_list_args = reqparse.RequestParser()
image_list_args.add_argument('format', default='txt', location='args', help='txt or csv')


@api.route('/<int:eval_id>/images')
class EvalImages(Resource):

    @api.expect(image_list_args)
    @login_required
    def get(self, eval_id):
        """ The pictures it used: txt (for Ultralytics, one path per line,
        next to the unzipped export) or csv """
        if not _allowed():
            return {'message': 'No permission to train models'}, 403
        evaluation = _get(eval_id)
        image_set = _set_of(evaluation) if evaluation is not None else None
        if image_set is None:
            return {'message': 'This evaluation has no image list'}, 404
        kind = image_list_args.parse_args()['format']
        if kind not in ('txt', 'csv'):
            return {'message': 'txt or csv'}, 400
        members = list(image_set.members)
        if kind == 'txt':
            body, mimetype = ''.join(f'./{m}\n' for m in members), 'text/plain; charset=utf-8'
        else:
            out = io.StringIO()
            writer = csv.writer(out)
            writer.writerow(['file_name', 'path', 'instances'])
            for member, count in zip(members, image_set.instances):
                writer.writerow([_spreadsheet_safe(os.path.basename(member)), _spreadsheet_safe(member), count])
            body, mimetype = '\ufeff' + out.getvalue(), 'text/csv; charset=utf-8'
        name = f'eval-{evaluation.id}-{evaluation.split}-{len(members)}.{kind}'
        return Response(body, mimetype=mimetype, headers={'Content-Disposition': f'attachment; filename="{name}"'})


@api.route('/<int:eval_id>/files/<string:name>')
class EvalFile(Resource):

    @login_required
    def get(self, eval_id, name):
        """ A plot of the evaluation """
        if not _allowed():
            return {'message': 'No permission to train models'}, 403
        evaluation = _get(eval_id)
        if evaluation is None or name not in _plots(evaluation):
            return {'message': 'Not found'}, 404
        return send_file(os.path.join(ev_util.eval_dir(evaluation.id), 'val', name), max_age=0)
