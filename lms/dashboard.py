"""Admin dashboard tiles, with their order and names kept in a JSON file."""

import json
import logging
import os
import tempfile

logger = logging.getLogger(__name__)

SECTIONS = ('content', 'actions')
SECTION_TITLES = {'content': 'Content', 'actions': 'Actions'}
MAX_LABEL_LENGTH = 60


def _tile(tile_id, label, icon, endpoint=None, element_id=None, modal=None, admin_new_only=False):
    return {'id': tile_id, 'label': label, 'icon': icon, 'endpoint': endpoint,
            'element_id': element_id, 'modal': modal, 'admin_new_only': admin_new_only}


# Tile ids are stored in the layout file, so keep them stable.
TILES = {
    'content': [
        _tile('question-bank', 'Question Bank', '\u2753', endpoint='question.list_questions_page'),
        _tile('edit-unused', 'Edit Unused Questions', '\u270f\ufe0f', endpoint='question.bulk_edit_page'),
        _tile('quizzes', 'Quizzes', '\U0001f4dd', endpoint='qb.quiz_list_page'),
        _tile('guided-practice', 'Guided Practice (GP)', '\U0001f9ed', endpoint='gp.gp_list_page',
              admin_new_only=True),
        _tile('videos', 'Videos', '\U0001f3a6', endpoint='lms.lesson_list'),
        _tile('interactions', 'Interactions', '\U0001f3ae', endpoint='lms.interactions_list'),
        _tile('units', 'Units', '\U0001f4cb', endpoint='lms.units_list'),
        _tile('upload-questions', 'Upload Questions', '\U0001f4e4', endpoint='question.upload_page'),
        _tile('upload-jobs', 'Question Upload Jobs', '\U0001f4cb', endpoint='upload_jobs.jobs'),
        _tile('upload-tokens', 'Upload API Tokens', '\U0001f511', endpoint='upload_jobs.tokens'),
    ],
    'actions': [
        _tile('add-user', 'Add a New User', '\U0001f464', modal='create-user-modal', admin_new_only=True),
        _tile('create-unit', 'Create Unit', '\U0001f5d2', element_id='btn-open-create-unit'),
        _tile('assign-unit', 'Assign Unit', '\U0001f3eb', endpoint='lms.unit_assign_page'),
        _tile('quiz-assign', 'Quiz Assign', '\U0001f464', endpoint='qb.assign_page'),
        _tile('fine-tune', 'Fine Tune Assignments', '\U0001f393', endpoint='lms.unit_finetune_page'),
        _tile('quiz-review', 'Quiz Review', '\U0001f50e', element_id='btn-open-review'),
        _tile('latest-report', 'Latest Report', '\U0001f4ca', endpoint='lms.latest_report'),
        _tile('video-quiz-report', 'Unit Video Quiz Report', '\U0001f4ca', endpoint='lms.unit_video_quiz_report'),
    ],
}


def read_layout(path):
    try:
        with open(path, encoding='utf-8') as handle:
            layout = json.load(handle)
        return layout if isinstance(layout, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        logger.exception('Could not read the dashboard layout %s', path)
        return {}


def dashboard_sections(path, is_admin_new):
    """Tiles in the saved order and names; tiles missing from the file keep their default place."""
    layout = read_layout(path)
    labels = layout.get('labels') if isinstance(layout.get('labels'), dict) else {}
    sections = []
    for key in SECTIONS:
        remaining = {tile['id']: tile for tile in TILES[key]}
        saved = layout.get(key) if isinstance(layout.get(key), list) else []
        ordered = [remaining.pop(tile_id) for tile_id in saved
                   if isinstance(tile_id, str) and tile_id in remaining]
        # A tile added after the layout was saved goes after its default predecessor.
        for index, tile in enumerate(TILES[key]):
            if tile['id'] in remaining:
                earlier = [t['id'] for t in TILES[key][:index]]
                position = max((i + 1 for i, t in enumerate(ordered) if t['id'] in earlier), default=0)
                ordered.insert(position, tile)
        sections.append({
            'key': key,
            'title': SECTION_TITLES[key],
            'tiles': [dict(tile, default_label=tile['label'], label=labels.get(tile['id']) or tile['label'])
                      for tile in ordered if is_admin_new or not tile['admin_new_only']],
        })
    return sections


def build_layout(data):
    """Validate a submitted layout and return what to store, or raise ValueError."""
    layout = {'labels': {}}
    for key in SECTIONS:
        items = data.get(key)
        if not isinstance(items, list):
            raise ValueError(f'{key} must be a list.')
        defaults = {tile['id']: tile['label'] for tile in TILES[key]}
        layout[key] = []
        for item in items:
            tile_id = item.get('id') if isinstance(item, dict) else None
            label = item.get('label') if isinstance(item, dict) else None
            if not isinstance(tile_id, str) or tile_id not in defaults or tile_id in layout[key]:
                raise ValueError('Unknown or repeated tile.')
            if not isinstance(label, str) or len(label.strip()) > MAX_LABEL_LENGTH:
                raise ValueError(f'Names must be {MAX_LABEL_LENGTH} characters or fewer.')
            layout[key].append(tile_id)
            # Only renamed tiles are stored, so clearing a name restores the default.
            if label.strip() and label.strip() != defaults[tile_id]:
                layout['labels'][tile_id] = label.strip()
    return layout


def write_layout(path, layout):
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=folder, suffix='.tmp')
    try:
        with os.fdopen(handle, 'w', encoding='utf-8') as stream:
            json.dump(layout, stream, indent=2, ensure_ascii=False)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)
