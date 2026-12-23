"""Model training runs (Ultralytics YOLO on a YOLO export), run one at a
time by the trainer service."""
import datetime
import time

from mongoengine import (DynamicDocument, SequenceField, IntField, StringField, ListField,
                         DateTimeField, DictField, BooleanField, FloatField)

# queued -> running -> done | failed | stopped
STATUSES = ('queued', 'running', 'done', 'failed', 'stopped')


class TrainRunModel(DynamicDocument):
    id = SequenceField(primary_key=True)
    name = StringField(default='')
    creator = StringField()
    export_id = IntField(required=True)
    dataset_id = IntField()
    dataset_names = ListField(StringField(), default=list)
    task = StringField(default='detect')
    #: model (base weights), epochs, imgsz, batch, patience, device
    params = DictField(default=dict)
    status = StringField(default='queued')
    stop_requested = BooleanField(default=False)
    #: removed as soon as the trainer has stopped it
    delete_requested = BooleanField(default=False)
    epoch = IntField(default=0)
    epochs = IntField(default=0)
    #: one row per finished epoch (columns of Ultralytics' results.csv)
    metrics = ListField(DictField(), default=list)
    log_tail = StringField(default='')
    error = StringField(default='')
    #: the trained weights, as a name in the models folder
    model_name = StringField()
    #: the trainer it must run on (a name; empty: whichever is free)
    target = StringField(default='')
    #: the trainer that runs / ran it
    worker = StringField(default='')
    #: a remote trainer still has its last finished epoch (last.pt), to resume
    has_last = BooleanField(default=False)
    created_at = DateTimeField(default=lambda: datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None))
    started_at = DateTimeField()
    ended_at = DateTimeField()

    meta = {'collection': 'train_run', 'indexes': ['status']}

    def to_dict(self, full=False):
        def iso(d):
            return d.isoformat() + 'Z' if d else None
        out = {
            'id': self.id, 'name': self.name, 'creator': self.creator, 'export_id': self.export_id,
            'dataset_id': self.dataset_id, 'dataset_names': list(self.dataset_names or []),
            'task': self.task, 'params': dict(self.params or {}), 'status': self.status,
            'stop_requested': bool(self.stop_requested), 'delete_requested': bool(self.delete_requested), 'epoch': self.epoch, 'epochs': self.epochs,
            'model_name': self.model_name, 'error': self.error,
            'target': self.target or '', 'worker': self.worker or '',
            'created_at': iso(self.created_at), 'started_at': iso(self.started_at), 'ended_at': iso(self.ended_at),
            'last': (self.metrics or [None])[-1],
        }
        if full:
            out['metrics'] = list(self.metrics or [])
            out['log_tail'] = self.log_tail or ''
        return out


class EvalSetModel(DynamicDocument):
    """The pictures evaluations used, fixed before they ran: the same for
    every model chosen together, and what makes a result reproducible."""
    id = SequenceField(primary_key=True)
    export_id = IntField(required=True)
    split = StringField(default='val')
    task = StringField(default='detect')
    run_ids = ListField(IntField(), default=list)
    exclude_seen = BooleanField(default=False)
    #: paths of the pictures in the export, with the objects of each
    members = ListField(StringField(), default=list)
    instances = ListField(IntField(), default=list)
    #: identifies the pictures: equal = the same questions
    fingerprint = StringField(default='')
    part_images = IntField(default=0)
    #: per run id: pictures of the part it was trained on, whether that is known
    seen = DictField(default=dict)
    seen_known = DictField(default=dict)
    #: per run id: pictures of the list that were its own val part
    selection = DictField(default=dict)
    #: images, instances, negatives, classes, sources
    composition = DictField(default=dict)
    created_at = DateTimeField(default=lambda: datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None))

    meta = {'collection': 'train_eval_set'}


class EvalRunModel(DynamicDocument):
    """A finished training measured on (a part of) another export."""
    id = SequenceField(primary_key=True)
    creator = StringField()
    run_id = IntField(required=True)
    #: copies: the page still reads when the run is removed
    run_name = StringField(default='')
    model_name = StringField()
    task = StringField(default='detect')
    #: the metrics of the epoch of those weights while training, to compare with
    train_best = DictField(default=dict)
    export_id = IntField(required=True)
    dataset_id = IntField()
    dataset_names = ListField(StringField(), default=list)
    #: train, val or test
    split = StringField(default='val')
    #: the pictures used (EvalSetModel); evaluations from before have none
    set_id = IntField()
    fingerprint = StringField(default='')
    set_instances = IntField()
    #: weights (best or last), imgsz, batch, exclude_seen, common_with (other runs)
    params = DictField(default=dict)
    status = StringField(default='queued')
    stop_requested = BooleanField(default=False)
    worker = StringField(default='')
    #: images of the part; how many the model was trained on (known: its
    #: training data can still be read); how many were evaluated
    images = IntField(default=0)
    seen_images = IntField(default=0)
    seen_known = BooleanField(default=False)
    evaluated_images = IntField(default=0)
    #: Ultralytics' results
    metrics = DictField(default=dict)
    speed = DictField(default=dict)
    per_class = ListField(DictField(), default=list)
    #: renumbered: the classes had other numbers; not_in_data: classes of the model the data lacks
    notes = DictField(default=dict)
    log_tail = StringField(default='')
    error = StringField(default='')
    created_at = DateTimeField(default=lambda: datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None))
    started_at = DateTimeField()
    ended_at = DateTimeField()

    meta = {'collection': 'train_eval', 'indexes': ['status']}

    def to_dict(self):
        def iso(d):
            return d.isoformat() + 'Z' if d else None
        return {
            'id': self.id, 'creator': self.creator, 'run_id': self.run_id, 'run_name': self.run_name,
            'model_name': self.model_name, 'task': self.task, 'train_best': dict(self.train_best or {}),
            'export_id': self.export_id, 'dataset_names': list(self.dataset_names or []), 'split': self.split,
            'params': dict(self.params or {}), 'status': self.status, 'stop_requested': bool(self.stop_requested),
            'images': self.images, 'seen_images': self.seen_images, 'seen_known': bool(self.seen_known),
            'evaluated_images': self.evaluated_images, 'set_id': self.set_id, 'fingerprint': self.fingerprint or '',
            'set_instances': self.set_instances, 'metrics': dict(self.metrics or {}),
            'speed': dict(self.speed or {}), 'per_class': list(self.per_class or []), 'notes': dict(self.notes or {}),
            'error': self.error, 'created_at': iso(self.created_at), 'started_at': iso(self.started_at),
            'ended_at': iso(self.ended_at),
        }


class TrainerStatusModel(DynamicDocument):
    """Heartbeat of a trainer (this server's, or a worker on another one):
    is it running, which GPU, what it is training. key: its name."""
    key = StringField(primary_key=True, default='trainer')
    #: local (reads the database) or remote (a worker over the web API)
    kind = StringField(default='local')
    #: the run it is training now (None: free)
    run_id = IntField()
    seen_at = DateTimeField()
    device = StringField(default='')
    version = StringField(default='')
    #: what the trainer's Ultralytics can train (trainer/catalog.py)
    catalog = DictField(default=dict)
    #: its GPU (trainer/gpu.py): name, util, mem_used, mem_total, procs, busy
    #: (used outside this site); None when unknown
    gpu = DictField(default=None, null=True)

    meta = {'collection': 'trainer_status'}


class SiteGpuModel(DynamicDocument):
    """What the site's own models (SAM, YOLO) hold of this server's graphics
    card, told by the website while they are on it: the trainer on the same
    card does not take that for someone else's."""
    key = StringField(primary_key=True, default='site')
    #: its process as nvidia-smi lists it (None: not known)
    pid = IntField(null=True)
    #: MB, with what CUDA itself takes
    mem = IntField(default=0)
    #: when this was told / when a model last ran (seconds, time.time())
    at = FloatField(default=0)
    used_at = FloatField(default=0)

    meta = {'collection': 'site_gpu'}

    @classmethod
    def report(cls, pid, mem, used_at=0):
        cls.objects(key='site').update_one(upsert=True, set__pid=pid, set__mem=int(mem),
                                           set__at=time.time(), set__used_at=used_at or 0)


class TrainWorkerModel(DynamicDocument):
    """Another server allowed to train (it connects with its token)."""
    name = StringField(primary_key=True)
    token_hash = StringField(required=True)
    created_by = StringField()
    created_at = DateTimeField(default=lambda: datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None))
    last_ip = StringField(default='')

    meta = {'collection': 'train_worker'}


class TrainUploadModel(DynamicDocument):
    """A model file (.pt weights or .yaml architecture) uploaded for training."""
    id = SequenceField(primary_key=True)
    filename = StringField(required=True)      # stored as, in .training/uploads/
    original = StringField(default='')
    kind = StringField(default='pt')           # pt | yaml
    size = IntField(default=0)
    uploader = StringField()
    created_at = DateTimeField(default=lambda: datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None))

    meta = {'collection': 'train_upload'}

    def to_dict(self):
        return {'id': self.id, 'name': self.original or self.filename, 'kind': self.kind, 'size': self.size,
                'uploader': self.uploader,
                'created_at': self.created_at.isoformat() + 'Z' if self.created_at else None}
