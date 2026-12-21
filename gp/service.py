"""GP lifecycle: create, save draft, publish, discard, delete and add to a unit."""

import hashlib
import json
from datetime import datetime, timezone

from db import db
from models import AUnit, GPExercise, GPVersion
from gp.validation import validate_document

CODE_PREFIX = 'GP-'


class GPError(Exception):
    """A request that cannot be applied. ``payload`` is returned as JSON with ``status``."""

    def __init__(self, status, message, **extra):
        super().__init__(message)
        self.status = status
        self.payload = {'ok': False, 'error': message, **extra}


class GPValidationError(GPError):
    def __init__(self, result):
        super().__init__(422, 'The GP document has errors.', errors=result.errors, warnings=result.warnings)


def _now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def document_hash(doc):
    return hashlib.sha256(json.dumps(doc, sort_keys=True, separators=(',', ':')).encode('utf-8')).hexdigest()


def _validated(doc):
    if not isinstance(doc, dict):
        raise GPError(400, 'The document must be a JSON object.')
    result = validate_document(doc)
    if not result.ok:
        raise GPValidationError(result)
    return result


def published_version(exercise):
    return db.session.get(GPVersion, exercise.published_version_id) if exercise.published_version_id else None


def editable_document(exercise):
    """The document the editor shows: the draft if there is one, else the published snapshot."""
    if exercise.draft_json is not None:
        return exercise.draft_json
    version = published_version(exercise)
    return version.document if version else None


def status_of(exercise):
    if not exercise.published_version_id:
        return 'draft'
    return 'published_with_draft' if exercise.draft_json is not None else 'published'


def units_containing(code):
    return [unit for unit in AUnit.query.order_by(AUnit.au_name).all()
            if code in [c.strip() for c in (unit.au_content or '').split('|')]]


def get_exercise(code):
    exercise = GPExercise.query.filter_by(code=code).first()
    if not exercise:
        raise GPError(404, f'GP {code} was not found.')
    return exercise


def create_exercise(doc, user, submission_id=None):
    """Validate and store a new draft GP. Returns (exercise, validation result)."""
    result = _validated(doc)
    exercise = GPExercise(
        title=doc['title'], draft_json=doc, draft_updated_at=_now(), created_by=user.id,
        upload_submission_id=submission_id, upload_hash=document_hash(doc) if submission_id else None,
    )
    db.session.add(exercise)
    db.session.flush()
    exercise.code = f'{CODE_PREFIX}{exercise.id:04d}'
    db.session.commit()
    return exercise, result


def save_draft(exercise, doc):
    result = _validated(doc)
    exercise.draft_json = doc
    exercise.title = doc['title']
    exercise.draft_updated_at = _now()
    db.session.commit()
    return result


def publish(exercise, user):
    """Snapshot the draft as the next immutable version. Attempts already pinned keep their version."""
    if exercise.draft_json is None:
        raise GPError(409, 'There are no draft changes to publish.')
    result = _validated(exercise.draft_json)
    latest = (db.session.query(db.func.max(GPVersion.version))
              .filter(GPVersion.exercise_id == exercise.id).scalar()) or 0
    version = GPVersion(exercise_id=exercise.id, version=latest + 1, document=exercise.draft_json,
                        published_by=user.id, published_at=_now())
    db.session.add(version)
    db.session.flush()
    exercise.published_version_id = version.id
    exercise.title = exercise.draft_json['title']
    exercise.draft_json = None
    exercise.draft_updated_at = None
    db.session.commit()
    return version, result


def discard_draft(exercise):
    if not exercise.published_version_id:
        raise GPError(409, 'A GP that was never published has no published version to revert to; delete it instead.')
    exercise.draft_json = None
    exercise.draft_updated_at = None
    db.session.commit()


def delete_exercise(exercise):
    if exercise.published_version_id:
        raise GPError(409, 'Published GPs cannot be deleted; remove them from units instead.')
    db.session.delete(exercise)
    db.session.commit()


def add_to_unit(exercise, unit):
    """Append the GP code to the end of the unit, like quizzes. Returns False if already present."""
    if not exercise.published_version_id:
        raise GPError(409, 'Publish the GP before adding it to a unit.')
    codes = [c for c in (unit.au_content or '').split('|') if c]
    if exercise.code in codes:
        return False
    unit.au_content = '|'.join(codes + [exercise.code])
    db.session.commit()
    return True
