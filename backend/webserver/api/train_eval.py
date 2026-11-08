"""A finished training measured on another export (a new split, new data):
queued here, run by this server's trainer. Needs the "train" permission."""
import os
import re
import shutil

from flask import send_file
from flask_login import current_user, login_required
from flask_restx import Namespace, Resource, reqparse

from database import EvalRunModel, ExportModel, TrainRunModel
from trainer import evaluate as ev_util
from ..util import activity
from .train import (_allowed, _best, _export_ok, _fitness_weights, _task_of, _trainer_alive, run_visible,
                    trainable_exports, trainers)

api = Namespace('evaluate', description='Measure a finished training on another export')

DONE_STATES = ('done', 'stopped')
ACTIVE = ('queued', 'running')
_PLOT = re.compile(r'^[\w.-]+\.(png|jpe?g)$', re.IGNORECASE)

pick_args = reqparse.RequestParser()
pick_args.add_argument('run_id', type=int, required=True, location='json')
pick_args.add_argument('export_id', type=int, required=True, location='json')
pick_args.add_argument('split', default='val', location='json')

create_args = pick_args.copy()
create_args.add_argument('weights', default='best', location='json', help='best or last')
create_args.add_argument('imgsz', type=int, location='json')
create_args.add_argument('batch', type=int, default=16, location='json')
create_args.add_argument('exclude_seen', type=bool, default=False, location='json')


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
    """(run, export, error): a finished run and an export the user may use,
    of the same task, with images in that part."""
    run = TrainRunModel.objects(id=args['run_id']).first()
    if run is None or not run_visible(run) or run.status not in DONE_STATES or not _weights_of(run):
        return None, None, 'Invalid training, or it has no trained model'
    export = ExportModel.objects(id=args['export_id']).first()
    if export is None or not _export_ok(export) or not export.path or not os.path.isfile(export.path):
        return None, None, 'Invalid export'
    if _task_of(export) != run.task:
        return None, None, f'The model is a {run.task} model; the export is {_task_of(export)}'
    if args.get('split') not in ev_util.PARTS or not ev_util.export_parts(export.path, run.task).get(args['split']):
        return None, None, f"The export has no {args.get('split')} images"
    return run, export, None


def _trained(run):
    export = ExportModel.objects(id=run.export_id).first()
    return ev_util.trained_on(run.task, export.path if export else None, run.id)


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
        run, export, error = _pick(args)
        if error:
            return {'message': error}, 400
        return ev_util.overlap(run.task, export.path, args['split'], _trained(run))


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
        run, export, error = _pick(args)
        if error:
            return {'message': error}, 400
        weights = args.get('weights') or 'best'
        if weights not in _weights_of(run):
            return {'message': f'This training has no {weights}.pt any more'}, 400
        imgsz = int(args.get('imgsz') or (run.params or {}).get('imgsz') or 640)
        imgsz = max(32, min(imgsz, 2048)) // 32 * 32
        batch = max(1, min(int(args.get('batch') or 16), 512))
        # compared with the same epoch of the training
        if weights == 'last':
            compare = _last_epoch(run)
        else:
            compare = _best(run, _fitness_weights()) or {}
        names = list(getattr(export, 'dataset_names', None) or [])
        if not names:
            from database import DatasetModel
            dataset = DatasetModel.objects(id=export.dataset_id).only('name').first()
            names = [dataset.name] if dataset else []
        evaluation = EvalRunModel(
            creator=current_user.username, run_id=run.id, run_name=run.name, model_name=run.model_name,
            task=run.task, train_best={'epoch': compare.get('epoch'), 'metrics': compare.get('metrics') or {}},
            export_id=export.id, dataset_id=export.dataset_id, dataset_names=names, split=args['split'],
            params={'weights': weights, 'imgsz': imgsz, 'batch': batch,
                    'exclude_seen': bool(args.get('exclude_seen'))})
        evaluation.save()
        activity.record('train', current_user, dataset_id=export.dataset_id,
                        detail={'evaluation': evaluation.id, 'run': run.id, 'export_id': export.id,
                                'split': args['split'], 'weights': weights},
                        text=f"{run.name} evaluate {args['split']}")
        return evaluation.to_dict()


def _get(eval_id):
    evaluation = EvalRunModel.objects(id=eval_id).first()
    return evaluation if evaluation is not None and _visible(evaluation, {}) else None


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
        return {**evaluation.to_dict(), 'log_tail': evaluation.log_tail or '', 'plots': _plots(evaluation)}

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
        evaluation.delete()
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
