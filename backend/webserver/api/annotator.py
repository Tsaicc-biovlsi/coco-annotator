import datetime

from flask_restx import Namespace, Resource
from flask_login import login_required, current_user
from flask import request

from ..util import query_util, coco_util, profile, thumbnails, activity
from ..util.trash import refresh_image
from ..sockets import image_saved
from .. import edit_lock, save_version
from geometry import polygon_to_rbbox

from config import Config
from database import (
    ImageModel,
    CategoryModel,
    AnnotationModel,
    SessionEvent
)

api = Namespace('annotator', description='Annotator related operations')


def _rounded(values):
    """Shape data rounded, so saving the same drawing again is not a change."""
    if isinstance(values, (list, tuple)):
        return [_rounded(v) for v in values]
    if isinstance(values, float):
        return round(values, 1)
    return values


CATEGORY_SETTINGS = ('color', 'keypoint_edges', 'keypoint_labels', 'keypoint_colors', 'supercategories')
#: what an entry may have without changing the annotation (time spent on it)
NOT_CONTENT = ('id', 'sessions')
OLD_PAGE = ('這個頁面是網站更新前開的，請重新整理後再編輯。 / '
            'This page was opened before the site was updated: please reload it.')


def _has_content(annotation):
    return isinstance(annotation, dict) and any(k not in NOT_CONTENT for k in annotation)


def _save_category(db_category, category):
    """Write the category settings that were sent (only those changed on the
    page are). Returns what was written. A category may be shared with other
    datasets: only its creator (or an admin) changes it."""
    if not current_user.can_edit(db_category):
        return {}
    update = {}
    if category.get('color'):
        update['color'] = category['color']
    for key in ('keypoint_edges', 'keypoint_labels', 'keypoint_colors'):
        if key in category:
            update[key] = category[key] or []
    if category.get('supercategories') is not None:
        parents = db_category.set_parents(category['supercategories'])
        if parents['supercategories'] != db_category.parents():
            update.update(parents)
    if update:
        db_category.update(**update)
    return update


def _save_sessions(db_annotation, sessions):
    """The time spent on an annotation, and the tools used."""
    events, total = [], 0
    for session in sessions:
        events.append(SessionEvent(
            user=current_user.username,
            created_at=datetime.datetime.fromtimestamp(int(session.get('start')) / 1e3),
            milliseconds=session.get('milliseconds'),
            tools_used=session.get('tools')))
        total += session.get('milliseconds')
    if events:
        db_annotation.update(add_to_set__events=events, inc__milliseconds=total)


def _save_annotation(db_annotation, annotation):
    """Write what was sent of an annotation; the rest stays as it is.
    Returns (id, has a shape, shape changed)."""
    old_shape = (db_annotation.segmentation or [], db_annotation.keypoints or [])
    new_segmentation, area = old_shape[0], db_annotation.area or 0
    update = {f'set__{key}': bool(annotation[key]) for key in ('isbbox', 'isrbbox') if key in annotation}
    for key in ('metadata', 'color'):
        if key in annotation:
            update[f'set__{key}'] = annotation[key]
    keypoints = old_shape[1]
    if 'keypoints' in annotation:
        keypoints = update['set__keypoints'] = annotation['keypoints'] or []

    # Paperjs objects are complex, so they will not always be passed
    paperjs_object = annotation.get('compoundPath') or []
    if len(paperjs_object) == 2:
        # Generate coco formatted segmentation data
        new_segmentation, area, bbox = coco_util.\
            paperjs_to_coco(db_annotation.width, db_annotation.height, paperjs_object)
        isrbbox = bool(annotation.get('isrbbox', db_annotation.isrbbox))
        rbbox = polygon_to_rbbox(new_segmentation[0]) if isrbbox and len(new_segmentation) == 1 else []
        update.update(set__segmentation=new_segmentation, set__area=area, set__bbox=bbox,
                      set__isrbbox=bool(rbbox), set__rbbox=rbbox, set__paper_object=paperjs_object)
    db_annotation.update(**update)

    changed = (_rounded(new_segmentation), _rounded(keypoints)) != \
        (_rounded(old_shape[0]), _rounded(old_shape[1]))
    return db_annotation.id, bool(keypoints) or area > 0, changed


@api.route('/data')
class AnnotatorData(Resource):

    @profile
    @login_required
    def post(self):
        """
        Called when saving data from the annotator client
        """
        data = request.get_json(force=True)
        image = data.get('image')
        dataset = data.get('dataset')
        image_id = image.get('id')
        
        image_model = ImageModel.objects(id=image_id).first()

        if image_model is None:
            return {'success': False, 'message': 'Image does not exist'}, 400

        # Saving needs being a member of the dataset (seeing it is not enough)
        db_dataset = current_user.editable_datasets.filter(id=image_model.dataset_id).first()
        if db_dataset is None:
            return {'success': False, 'message': 'You can not edit this dataset'}, 403

        # Soft edit lock: someone else is editing this image right now.
        # Saving would overwrite their work with this page's stale state.
        lock_holder = edit_lock.holder(image_id)
        if lock_holder and lock_holder != current_user.username:
            return {'success': False, 'locked_by': lock_holder,
                    'message': f'{lock_holder} is editing this image'}, 409

        # what this save changes (a page sends only that)
        entries = [c for c in data.get('categories') or [] if isinstance(c, dict)]
        content = 'metadata' in image or 'labels' in image or any(
            any(k in c for k in CATEGORY_SETTINGS) or any(_has_content(a) for a in c.get('annotations') or [])
            for c in entries)
        version = image_model.version or 0
        if content:
            # refused when another page has saved since this one loaded the image
            version = save_version.claim(image_id, image.get('version'), data.get('page'))
            if version is None:
                old_page = image.get('version') is None
                return {'success': False, 'code': 'version', 'version': save_version.current(image_id),
                        'message': OLD_PAGE if old_page else
                        'This image was saved from another page since it was loaded here'}, 409

        if isinstance(dataset, dict) and 'annotate_url' in dataset:
            db_dataset.update(annotate_url=dataset.get('annotate_url') or '')

        # only this dataset's categories (and those already used on the image)
        used = AnnotationModel.objects(image_id=image_id).distinct('category_id')
        categories = CategoryModel.objects(id__in=list(set(db_dataset.categories or []) | set(used)))
        annotations = AnnotationModel.objects(image_id=image_id)

        current_user.update(preferences=data.get('user', {}))

        saved = []       # (annotation id, has a shape, shape changed) for the activity log
        written = []     # annotation ids whose content was written
        settings = []    # category settings written, for the other pages
        # Iterate every category passed in the data
        for category in entries:
            # Find corresponding category object in the database
            db_category = categories.filter(id=category.get('id')).first()
            if db_category is None:
                continue

            changed = _save_category(db_category, category)
            if changed:
                settings.append({'id': db_category.id, **changed})

            # Iterate every annotation from the data annotations
            for annotation in category.get('annotations') or []:
                # Find corresponding annotation object in database
                db_annotation = annotations.filter(id=annotation.get('id')).first()
                if db_annotation is None:
                    continue
                _save_sessions(db_annotation, annotation.get('sessions') or [])
                if _has_content(annotation):
                    saved.append(_save_annotation(db_annotation, annotation))
                    written.append(db_annotation.id)

        activity.annotations_saved(current_user, image_model, saved)

        update = {}
        if 'metadata' in image:
            update['set__metadata'] = image.get('metadata') or {}
        if 'labels' in image:
            own = AnnotationModel.objects(image_id=image_id, deleted=False).distinct('category_id')
            allowed = set(db_dataset.categories or []) - set(own)
            update['set__label_ids'] = sorted({c for c in image.get('labels') or [] if c in allowed})
        if content:
            update['set__regenerate_thumbnail'] = True
        if update:
            image_model.update(**update)
        # how many annotations and which categories: from the database, never
        # from what a page happened to send
        refresh_image(image_id, thumbnail=False)

        if content:
            thumbnails.generate_thumbnail(image_model)
            image_saved(image_id, {
                'version': version, 'page': str(data.get('page') or '')[:64],
                'annotations': [query_util.fix_ids(a) for a in AnnotationModel.objects(
                    id__in=written, deleted=False).exclude('events')],
                'categories': settings,
                **({'metadata': update['set__metadata']} if 'set__metadata' in update else {}),
            })
        # still being worked on: the edit lock does not go stale while saving goes on
        edit_lock.touch(image_id, current_user.username)

        return {"success": True, "version": version}


@api.route('/data/<int:image_id>')
class AnnotatorId(Resource):

    @profile
    @login_required
    def get(self, image_id):
        """ Called when loading from the annotator client """
        image = ImageModel.objects(id=image_id)\
            .exclude('events').first()

        if image is None:
            return {'success': False, 'message': 'Could not load image'}, 400

        dataset = current_user.datasets.filter(id=image.dataset_id).first()
        if dataset is None:
            return {'success': False, 'message': 'Could not find associated dataset'}, 400

        categories = CategoryModel.objects(deleted=False)\
            .in_bulk(dataset.categories).items()

        # Get next and previous image
        images = ImageModel.objects(dataset_id=dataset.id, deleted=False)
        pre = images.filter(file_name__lt=image.file_name).order_by('-file_name').first()
        nex = images.filter(file_name__gt=image.file_name).order_by('file_name').first()

        preferences = {}
        if not Config.LOGIN_DISABLED:
            preferences = current_user.preferences

        # Generate data about the image to return to client
        data = {
            'image': query_util.fix_ids(image),
            'categories': [],
            'dataset': query_util.fix_ids(dataset),
            'preferences': preferences,
            'permissions': {
                'dataset': dataset.permissions(current_user),
                'image': image.permissions(current_user)
            }
        }

        from .review import image_review_info
        data['review'] = image_review_info(image)

        data['image']['previous'] = pre.id if pre else None
        data['image']['next'] = nex.id if nex else None

        # Optimize query: query all annotation of specific image, and then categorize them according to the categories.
        all_annotations = AnnotationModel.objects(image_id=image_id, deleted=False).exclude('events').all()

        for category in categories:
            category = query_util.fix_ids(category[1])
            category_id = category.get('id')
            
            annotations = []
            for annotation in all_annotations:
                if annotation['category_id'] == category_id:
                    annotations.append(query_util.fix_ids(annotation))

            category['show'] = True
            category['visualize'] = False
            category['annotations'] = [] if annotations is None else annotations
            data.get('categories').append(category)

        return data
