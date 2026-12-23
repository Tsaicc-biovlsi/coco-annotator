"""Puts right what images record about their annotations: how many, whether
the image is annotated and its categories (the dataset page counts and filters
by them). Counted as the site does after every save (``ImageModel.recount``).

    python -m database.recount            what is wrong; changes nothing
    python -m database.recount --json     the same, with every image: old and new values
    python -m database.recount --apply    writes it

Writes ``num_annotations``, ``annotated``, ``category_ids`` and ``label_ids``
of the images that are wrong, not the review. Categories ticked in label mode
before they had a field of their own go into ``label_ids`` first
(``old_ticks``), so they are not lost.

An annotation with a shape but without an area is not counted. Its ``area``
(and ``bbox``, if it has none) are filled in first, as a save would; the rest
of the annotations stays as it is. Some have no area to fill in: a sliver
thinner than a pixel stays at 0, and is not counted after a save either.
"""
import json
import sys
from collections import defaultdict

from mongoengine import Q

from . import connect_mongo
from .annotations import AnnotationModel, missing_size
from .datasets import DatasetModel
from .images import COUNTED, ImageModel, image_record, old_ticks

FIELDS = ('num_annotations', 'annotated', 'category_ids')
#: with a shape, but not counted: no area
WITHOUT_AREA = (Q(deleted=False) & Q(segmentation__0__exists=True) & Q(keypoints__0__exists=False)
                & (Q(area=None) | Q(area__lte=0)))


def _change(row, categories, had_annotations, dataset_categories):
    """{'from': .., 'to': ..} with the fields of an image that are wrong, or None."""
    labels = row.get('label_ids')
    ticks = old_ticks(row.get('category_ids'), dataset_categories, had_annotations) if labels is None else labels
    stored = {'num_annotations': row.get('num_annotations') or 0, 'annotated': bool(row.get('annotated')),
              'category_ids': row.get('category_ids') or []}
    right = image_record(categories, ticks, row.get('image_class'))
    wrong = [k for k in FIELDS if (sorted(stored[k]) if k == 'category_ids' else stored[k]) != right[k]]
    if not wrong and not (labels is None and ticks):
        return None
    before, after = {k: stored[k] for k in wrong}, {k: right[k] for k in wrong}
    if labels is None:
        before['label_ids'], after['label_ids'] = None, ticks
    return {'from': before, 'to': after}


def _sizes():
    """The annotations without an area: (those that get one, how many have none to get)."""
    fill, none = [], 0
    for row in AnnotationModel.objects(WITHOUT_AREA).only(
            'image_id', 'category_id', 'segmentation', 'area', 'bbox', 'width', 'height').as_pymongo():
        size = missing_size(row)
        if size:
            fill.append({'id': row['_id'], 'image_id': row['image_id'], 'category_id': row.get('category_id'),
                         'from': {k: row.get(k) for k in size}, 'to': size})
        else:
            none += 1
    return fill, none


def survey():
    """Every image (not in the trash) whose record is wrong, and the
    annotations whose area is missing. Only reads."""
    datasets = {d['_id']: d for d in DatasetModel.objects.only('name', 'categories').as_pymongo()}
    counted = defaultdict(list)
    for group in AnnotationModel.objects(COUNTED).aggregate([
            {'$group': {'_id': {'image': '$image_id', 'category': '$category_id'}, 'n': {'$sum': 1}}}]):
        counted[group['_id'].get('image')] += [group['_id'].get('category')] * group['n']
    sizes, without = _sizes()
    for annotation in sizes:  # counted once they have it
        counted[annotation['image_id']].append(annotation['category_id'])
    ever = set(AnnotationModel.objects.distinct('image_id'))

    images, changes = 0, []
    for row in ImageModel.objects(deleted=False).only(
            'dataset_id', 'file_name', 'label_ids', 'image_class', *FIELDS).as_pymongo():
        images += 1
        dataset = datasets.get(row.get('dataset_id')) or {}
        change = _change(row, counted.get(row['_id'], []), row['_id'] in ever, dataset.get('categories'))
        if change:
            changes.append({'id': row['_id'], 'dataset_id': row.get('dataset_id'),
                            'dataset': dataset.get('name'), 'file_name': row.get('file_name'), **change})
    return {'images': images, 'to_change': len(changes), **_totals(changes), 'changes': changes,
            'areas': {'to_fill': len(sizes), 'none_to_fill': without}, 'annotations': sizes}


def _totals(changes):
    def went(key, test):
        return sum(1 for c in changes if key in c['to'] and test(c['from'][key], c['to'][key]))

    return {
        'too_many': went('num_annotations', lambda old, new: old > new),
        'too_few': went('num_annotations', lambda old, new: old < new),
        'annotated': {'to_true': went('annotated', lambda old, new: new),
                      'to_false': went('annotated', lambda old, new: not new)},
        'categories': went('category_ids', lambda old, new: True),
        'ticks_kept': went('label_ids', lambda old, new: bool(new)),
    }


def _table(changes):
    """The numbers per dataset, the most changes first."""
    by_dataset = defaultdict(list)
    for change in changes:
        by_dataset[(change['dataset_id'], change['dataset'])].append(change)
    yield ('dataset', 'images', 'too many', 'too few', 'annotated', 'not annot.', 'categories', 'ticks kept')
    for (dataset_id, name), rows in sorted(by_dataset.items(), key=lambda item: -len(item[1])):
        t = _totals(rows)
        yield (f"#{dataset_id} {name or '(gone)'}", len(rows), t['too_many'], t['too_few'],
               t['annotated']['to_true'], t['annotated']['to_false'], t['categories'], t['ticks_kept'])


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    apply = '--apply' in argv
    report = {'applied': apply, **survey()}
    if apply:
        for annotation in report['annotations']:
            # (not when a save has given it one meanwhile)
            AnnotationModel.objects(WITHOUT_AREA & Q(id=annotation['id'])).update(
                **{f'set__{key}': value for key, value in annotation['to'].items()})
        for change in report['changes']:
            # counted again from the database: someone may have saved it since
            ImageModel.recount(change['id'])
    if '--json' in argv:
        print(json.dumps(report, ensure_ascii=False))
        return
    print(f"{report['images']} images, {report['to_change']} {'put right' if apply else 'to put right'}")
    areas = report['areas']
    if areas['to_fill'] or areas['none_to_fill']:
        print(f"  annotations with a shape but no area: {areas['to_fill']} {'filled in' if apply else 'to fill in'}, "
              f"{areas['none_to_fill']} have none (thinner than a pixel, or under 3 points)")
    if report['changes']:
        print(f"  number of annotations: {report['too_many']} too many, {report['too_few']} too few")
        print(f"  annotated: {report['annotated']['to_true']} become annotated, "
              f"{report['annotated']['to_false']} become not annotated")
        print(f"  categories: {report['categories']}; ticked in label mode, kept: {report['ticks_kept']}\n")
        for first, *numbers in _table(report['changes']):
            print(f"  {first:<32}" + ''.join(f"{n:>12}" for n in numbers))
    if not apply:
        print("\nNothing was changed. --json lists every image, --apply writes the right values.")


if __name__ == '__main__':
    connect_mongo('recount')
    main()
