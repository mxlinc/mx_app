"""Validation and grading for multi-hotspot questions."""

import base64
import binascii
import io
import logging
import uuid
from decimal import Decimal, InvalidOperation

from PIL import Image, UnidentifiedImageError
from sqlalchemy.exc import SQLAlchemyError

from db import db
from models import QBank
from qb.db_utils import create_question_safely
from qb.handlers.common import generate_question_html, save_image_from_data_url
from qb.question_upload import MAX_IMAGE_BYTES, MAX_IMAGE_PIXELS, remove_uncommitted_image

logger = logging.getLogger(__name__)


class MHSError(ValueError):
    """Invalid MHS question or answer."""


def _number(value, name, precision=None):
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        raise MHSError(f'{name} must be a number.')
    try:
        number = Decimal(str(value))
    except InvalidOperation as exc:
        raise MHSError(f'{name} must be a number.') from exc
    if not number.is_finite() or not 0 <= number <= 1:
        raise MHSError(f'{name} must be between 0 and 1.')
    if precision is not None and number.as_tuple().exponent < -precision:
        raise MHSError(f'{name} must have at most {precision} decimal places.')
    return number


def validate_mhs(question, *, require_image=True):
    """Validate an MHS document without modifying it or writing to storage."""
    if not isinstance(question, dict) or question.get('type') != 'mhs':
        raise MHSError('Question type must be mhs.')
    stem = question.get('stem')
    if not isinstance(stem, dict) or not isinstance(stem.get('latex'), str) or not stem['latex'].strip():
        raise MHSError('Question text is required.')
    if 'feedback' in stem:
        feedback = stem['feedback']
        if not isinstance(feedback, dict) or not isinstance(feedback.get('latex'), str) or not feedback['latex'].strip():
            raise MHSError('Feedback must be nonempty text.')
    image = question.get('image')
    if not isinstance(image, dict) or not isinstance(image.get('alt'), str) or not image['alt'].strip():
        raise MHSError('Image alt text is required.')
    if require_image and (not isinstance(image.get('src'), str) or not image['src'].strip()):
        raise MHSError('An image is required.')
    if question.get('mode') not in ('single', 'all'):
        raise MHSError('Mode must be single or all.')
    if question.get('visibility') not in ('visible', 'hidden'):
        raise MHSError('Visibility must be visible or hidden.')
    hotspots = question.get('hotspots')
    if not isinstance(hotspots, list) or not 1 <= len(hotspots) <= 5:
        raise MHSError('Provide between one and five hotspots.')
    rectangles = []
    ids = set()
    for index, hotspot in enumerate(hotspots, 1):
        if not isinstance(hotspot, dict) or hotspot.get('id') != f'hotspot{index}':
            raise MHSError('Hotspot IDs must be numbered consecutively from hotspot1.')
        ids.add(hotspot['id'])
        if any(isinstance(hotspot.get(key), bool)
               or not isinstance(hotspot.get(key), (int, float, Decimal))
               for key in ('x', 'y', 'width', 'height')):
            raise MHSError(f'{hotspot["id"]} coordinates must be numbers.')
        x, y, width, height = (
            _number(hotspot.get(key), f'{hotspot["id"]} {key}', 6)
            for key in ('x', 'y', 'width', 'height')
        )
        if width <= 0 or height <= 0 or x + width > 1 or y + height > 1:
            raise MHSError(f'{hotspot["id"]} must have positive size and fit within the image.')
        rect = (x, y, x + width, y + height)
        for other in rectangles:
            if rect[0] <= other[2] and other[0] <= rect[2] and rect[1] <= other[3] and other[1] <= rect[3]:
                raise MHSError('Hotspots must not overlap or touch.')
        rectangles.append(rect)
    answer = question.get('answer')
    correct = answer.get('correct_hotspot_ids') if isinstance(answer, dict) else None
    if not isinstance(correct, list) or not correct or any(not isinstance(item, str) for item in correct):
        raise MHSError('Select at least one correct hotspot.')
    if len(set(correct)) != len(correct) or not set(correct) <= ids:
        raise MHSError('Correct hotspot IDs must be distinct and exist in the question.')


def question_from_upload(stem_text, fields):
    if not fields.get('image'):
        raise MHSError('MHS requires an image in a ZIP archive.')
    hotspots = []
    for index in range(1, 6):
        key = f'hotspot{index}'
        if key not in fields:
            if any(f'hotspot{later}' in fields for later in range(index + 1, 6)):
                raise MHSError('Hotspot IDs must be numbered consecutively.')
            break
        parts = fields[key].split(',')
        if len(parts) != 4:
            raise MHSError(f'{key} must contain x,y,width,height.')
        coordinates = [_number(part.strip(), key, 6) for part in parts]
        hotspots.append(dict(zip(('id', 'x', 'y', 'width', 'height'), [key, *coordinates])))
    stem = {'latex': stem_text}
    if 'feedback' in fields:
        stem['feedback'] = {'latex': fields['feedback']}
    question = {
        'type': 'mhs', 'stem': stem,
        'image': {'alt': fields.get('image_alt', '')},
        'mode': fields.get('mode', '').lower(),
        'visibility': fields.get('visibility', '').lower(),
        'hotspots': hotspots,
        'answer': {'correct_hotspot_ids': [v.strip().lower() for v in fields.get('answer', '').split(',') if v.strip()]},
    }
    validate_mhs(question, require_image=False)
    for hotspot in hotspots:
        for key in ('x', 'y', 'width', 'height'):
            hotspot[key] = float(hotspot[key])
    return question


def _png_data_url(value):
    if not isinstance(value, str) or ',' not in value:
        raise MHSError('Upload a PNG or JPEG image.')
    header, encoded = value.split(',', 1)
    if header not in ('data:image/png;base64', 'data:image/jpeg;base64'):
        raise MHSError('Upload a PNG or JPEG image.')
    if len(encoded) > ((MAX_IMAGE_BYTES + 2) // 3) * 4:
        raise MHSError('Image exceeds the upload limit.')
    try:
        content = base64.b64decode(encoded, validate=True)
        if len(content) > MAX_IMAGE_BYTES:
            raise MHSError('Image exceeds the upload limit.')
        with Image.open(io.BytesIO(content)) as image:
            expected = 'PNG' if header == 'data:image/png;base64' else 'JPEG'
            if image.format != expected or image.width * image.height > MAX_IMAGE_PIXELS:
                raise MHSError('Invalid image format or image exceeds the pixel limit.')
            image.load()
            png = io.BytesIO()
            image.convert('RGBA').save(png, format='PNG')
    except (binascii.Error, UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise MHSError('Invalid PNG or JPEG image.') from exc
    return 'data:image/png;base64,' + base64.b64encode(png.getvalue()).decode('ascii')


class MHSHandler:
    @staticmethod
    def prepare_html(question):
        return generate_question_html(question)

    @staticmethod
    def order_json(question):
        return question

    @staticmethod
    def save_question(data, *, commit=True, upload=False):
        """Validate first, then save an MHS question in the caller's transaction."""
        filename = None
        commit_started = False
        try:
            question = MHSHandler.prepare_html(data['question'])
            if not isinstance(question, dict):
                raise MHSError('Question must be an object.')
            question = dict(question)
            image = dict(question.get('image') or {})
            question['image'] = image
            existing = None
            if data.get('id'):
                existing = db.session.get(QBank, data['id'])
                if not existing or existing.type != 'mhs':
                    raise MHSError('Only an existing MHS question can be edited as MHS.')
                if not data.get('image_data_url'):
                    if data.get('remove_image'):
                        raise MHSError('An image is required.')
                    image['src'] = (existing.json.get('image') or {}).get('src')
            image_data = data.get('image_data_url')
            if upload:
                if commit or existing or image_data:
                    raise MHSError('An upload image must be attached before committing.')
                validate_mhs(question, require_image=False)
            else:
                validate_mhs(question, require_image=not bool(image_data))
            if image_data:
                png = _png_data_url(image_data)
                filename = f'mhs-{uuid.uuid4().hex}.png'
                image['src'] = save_image_from_data_url(png, filename)
                if not image['src']:
                    raise MHSError('Unable to save the image.')
                validate_mhs(question)
            if existing:
                question['id'] = existing.id
                existing.json = question
                existing.topic = data.get('topic', '')
                existing.subtopic = data.get('subtopic', '')
                existing.level = data.get('level', '')
                saved, error = existing, None
            else:
                saved, error = create_question_safely(
                    'mhs', data.get('topic', ''), data.get('subtopic', ''),
                    data.get('level', ''), question, commit=False,
                )
            if error:
                raise MHSError(error)
            if commit:
                commit_started = True
                db.session.commit()
            return saved, None
        except (MHSError, KeyError, TypeError, OSError, SQLAlchemyError) as exc:
            db.session.rollback()
            if filename and not commit_started:
                remove_uncommitted_image(filename)
            if not isinstance(exc, MHSError):
                logger.exception('Unable to save MHS question')
            return None, str(exc)
