"""Admin GP pages and APIs: list, upload, editor, preview grading, publish and unit membership."""

import logging
import uuid
from functools import wraps

from flask import Blueprint, abort, jsonify, render_template, request
from flask_login import current_user, login_required
from sqlalchemy.exc import IntegrityError

from db import db
from models import AUnit, GPAttempt, GPExercise, GPResponse, GPVersion, UserTable
from gp import service
from gp.grading import evaluate_try
from gp.service import GPError
from gp.validation import validate_document
from qb.upload_jobs import _token_user

logger = logging.getLogger(__name__)
gp_bp = Blueprint('gp', __name__)
MAX_UPLOAD_BYTES = 1024 * 1024


def _is_gp_admin(user):
    return bool(user and user.is_active and user.user_role == 'admin_new')


def admin_page(function):
    @wraps(function)
    @login_required
    def wrapped(*args, **kwargs):
        if not _is_gp_admin(current_user):
            abort(403)
        return function(*args, **kwargs)
    return wrapped


def admin_api(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        if not current_user.is_authenticated or not _is_gp_admin(current_user):
            return jsonify({'ok': False, 'error': 'Forbidden'}), 403
        try:
            return function(*args, **kwargs)
        except GPError as exc:
            db.session.rollback()
            return jsonify(exc.payload), exc.status
    return wrapped


def _json_body():
    if request.content_length is not None and request.content_length > MAX_UPLOAD_BYTES:
        raise GPError(413, 'The document is larger than 1 MB.')
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise GPError(400, 'Send a JSON object.')
    return data


def _summary(exercise):
    version = service.published_version(exercise)
    document = service.editable_document(exercise) or {}
    return {
        'code': exercise.code,
        'title': exercise.title,
        'status': service.status_of(exercise),
        'version': version.version if version else None,
        'published_at': version.published_at.isoformat() if version else None,
        'question_count': len(document.get('questions', [])),
        'updated_at': (exercise.draft_updated_at or (version.published_at if version else exercise.created_at)).isoformat(),
        'units': [{'au_id': u.au_id, 'au_name': u.au_name} for u in service.units_containing(exercise.code)],
    }


# ── Pages ────────────────────────────────────────────────────────────────

@gp_bp.get('/gp/list')
@admin_page
def gp_list_page():
    exercises = GPExercise.query.order_by(GPExercise.id.desc()).all()
    return render_template('gp_list.html', page_title='Guided Practice',
                           exercises=[_summary(e) for e in exercises])


@gp_bp.get('/gp/new')
@admin_page
def gp_new_page():
    return render_template('gp_editor.html', page_title='New Guided Practice', code=None)


@gp_bp.get('/gp/<code>/edit')
@admin_page
def gp_edit_page(code):
    exercise = GPExercise.query.filter_by(code=code).first_or_404()
    return render_template('gp_editor.html', page_title=f'{exercise.code} · {exercise.title}', code=exercise.code)


# ── Editor APIs ──────────────────────────────────────────────────────────

@gp_bp.get('/gp/api/<code>')
@admin_api
def gp_get(code):
    exercise = service.get_exercise(code)
    return jsonify({'ok': True, **_summary(exercise), 'document': service.editable_document(exercise)})


@gp_bp.post('/gp/api/validate')
@admin_api
def gp_validate():
    """Validate the whole document and sanitize each question's diagram for preview.

    Each question is also validated on its own so that one broken card does not stop
    the others from previewing.
    """
    doc = _json_body().get('document')
    if not isinstance(doc, dict):
        raise GPError(400, 'Send {"document": {...}}.')
    result = validate_document(doc)
    previews = {}
    questions = doc.get('questions')
    if isinstance(questions, list):
        for index, question in enumerate(questions):
            single = validate_document({'schema_version': doc.get('schema_version'),
                                        'title': doc.get('title') or 'Preview', 'questions': [question]})
            if single.ok:
                previews[index] = {'svg': single.svgs.get(0)}
    return jsonify({'ok': result.ok, 'errors': result.errors, 'warnings': result.warnings, 'previews': previews})


@gp_bp.post('/gp/api/upload')
@admin_api
def gp_upload_session():
    doc = _json_body().get('document')
    exercise, result = service.create_exercise(doc, current_user)
    return jsonify({'ok': True, 'gp_code': exercise.code, 'edit_url': f'/gp/{exercise.code}/edit',
                    'warnings': result.warnings}), 201


@gp_bp.post('/gp/api/<code>/draft')
@admin_api
def gp_save_draft(code):
    exercise = service.get_exercise(code)
    result = service.save_draft(exercise, _json_body().get('document'))
    return jsonify({'ok': True, 'warnings': result.warnings, **_summary(exercise)})


@gp_bp.post('/gp/api/<code>/publish')
@admin_api
def gp_publish(code):
    exercise = service.get_exercise(code)
    version, result = service.publish(exercise, current_user)
    logger.info('GP published: %s v%s by %s', exercise.code, version.version, current_user.username)
    return jsonify({'ok': True, 'warnings': result.warnings, **_summary(exercise)})


@gp_bp.post('/gp/api/<code>/discard-draft')
@admin_api
def gp_discard_draft(code):
    exercise = service.get_exercise(code)
    service.discard_draft(exercise)
    return jsonify({'ok': True, **_summary(exercise)})


@gp_bp.post('/gp/api/<code>/delete')
@admin_api
def gp_delete(code):
    exercise = service.get_exercise(code)
    service.delete_exercise(exercise)
    logger.info('GP deleted: %s by %s', code, current_user.username)
    return jsonify({'ok': True})


@gp_bp.post('/gp/api/<code>/add-to-unit')
@admin_api
def gp_add_to_unit(code):
    exercise = service.get_exercise(code)
    unit = db.session.get(AUnit, _json_body().get('au_id'))
    if not unit:
        raise GPError(404, 'Unit not found.')
    added = service.add_to_unit(exercise, unit)
    return jsonify({'ok': True, 'added': added, 'au_content': unit.au_content})


@gp_bp.post('/gp/api/preview/grade')
@admin_api
def gp_preview_grade():
    """Stateless grading for admin preview. Nothing is stored."""
    data = _json_body()
    input_def = data.get('input')
    try_number = data.get('try')
    if not isinstance(input_def, dict) or try_number not in (1, 2):
        raise GPError(400, 'Send {"input": {...}, "raw": ..., "try": 1 or 2}.')
    try:
        result = evaluate_try(input_def, data.get('raw'), try_number)
    except (KeyError, TypeError, ValueError):
        raise GPError(400, 'The input definition is not valid; apply the question first.')
    result.pop('grade', None)
    return jsonify({'ok': True, **result})


# ── Admin attempt inspection and version preview ─────────────────────────

@gp_bp.get('/gp/<code>/preview')
@admin_page
def gp_version_preview(code):
    """Preview a specific published version (the one a student's attempt is pinned to)."""
    exercise = GPExercise.query.filter_by(code=code).first_or_404()
    number = request.args.get('version', type=int)
    query = GPVersion.query.filter_by(exercise_id=exercise.id)
    version = (query.filter_by(version=number).first() if number
               else query.order_by(GPVersion.version.desc()).first())
    if not version:
        abort(404)
    return render_template('gp_preview.html', page_title=f'{exercise.code} v{version.version} preview',
                           code=exercise.code, version=version.version, document=version.document)


@gp_bp.get('/gp/admin/attempts')
@admin_page
def gp_admin_attempts():
    from gp.attempts import outcome_counts, progress_label, score_label
    student = db.session.get(UserTable, request.args.get('student', type=int) or 0)
    exercise = GPExercise.query.filter_by(code=request.args.get('gp', '')).first()
    if not student or not exercise:
        abort(404)
    rows = []
    for attempt in (GPAttempt.query.filter_by(user_id=student.id, exercise_id=exercise.id)
                    .order_by(GPAttempt.id.desc()).all()):
        version = db.session.get(GPVersion, attempt.version_id)
        questions = version.document['questions']
        responses = (GPResponse.query.filter_by(attempt_id=attempt.id)
                     .order_by(GPResponse.created_at, GPResponse.id).all())
        by_input = {}
        for response in responses:
            by_input.setdefault((response.question_id, response.input_id), []).append(response)
        end = attempt.completed_at or attempt.last_activity_at
        rows.append({
            'attempt': attempt,
            'version': version.version,
            'progress': progress_label(attempt, len(questions)),
            'score': score_label(outcome_counts(attempt.id)),
            'elapsed': end - attempt.started_at if end and attempt.started_at else None,
            'questions': [{
                'id': q['id'], 'instruction': q['instruction'],
                'inputs': [{'id': i['id'], 'label': i['label'], 'answer': i['answers'][0],
                            'tries': by_input.get((q['id'], i['id']), [])} for i in q['inputs']],
            } for q in questions],
        })
    return render_template('gp_attempts.html', page_title=f'{exercise.code} · {student.full_name or student.username}',
                           exercise=exercise, student=student, rows=rows)


@gp_bp.post('/gp/api/admin/reset')
@admin_api
def gp_admin_reset():
    """Reset GP for one student: close the current attempt (history kept) and reassign."""
    from gp.attempts import reset_for_student
    data = _json_body()
    student = db.session.get(UserTable, data.get('student_id') or 0)
    exercise = GPExercise.query.filter_by(code=data.get('gp') or '').first()
    if not student or not exercise:
        raise GPError(404, 'Student or GP not found.')
    closed = reset_for_student(student, exercise)
    logger.info('GP reset: %s for %s (closed attempt %s) by %s',
                exercise.code, student.username, closed.id if closed else None, current_user.username)
    return jsonify({'ok': True, 'closed_attempt': closed.id if closed else None})


# ── Token upload API (Client/GP_AUTHORING.md) ────────────────────────────

def _upload_error(status, code, message, **extra):
    return jsonify({'error': {'code': code, 'message': message}, **extra}), status


@gp_bp.post('/api/gp-uploads')
def gp_upload_api():
    user = _token_user()
    if not user:
        return _upload_error(401, 'unauthorized', 'A valid upload token is required.')
    if user.user_role != 'admin_new':
        return _upload_error(403, 'forbidden', 'The token user must have the admin_new role.')
    if request.content_length is not None and request.content_length > MAX_UPLOAD_BYTES:
        return _upload_error(413, 'too_large', 'The request body is larger than 1 MB.')
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not isinstance(data.get('document'), dict):
        return _upload_error(400, 'invalid_request', 'Send {"submission_id": "<uuid>", "document": {...}}.')
    try:
        submission_id = str(uuid.UUID(str(data.get('submission_id', ''))))
    except ValueError:
        return _upload_error(400, 'invalid_submission_id', 'submission_id must be a UUID.')
    doc = data['document']

    def accepted(exercise, status, warnings):
        return jsonify({'submission_id': submission_id, 'gp_code': exercise.code, 'status': 'draft',
                        'edit_url': f'/gp/{exercise.code}/edit', 'warnings': warnings}), status

    def replay(existing):
        if existing.upload_hash != service.document_hash(doc):
            return _upload_error(409, 'submission_conflict', 'submission_id was already used for a different document.')
        return accepted(existing, 200, validate_document(doc).warnings)

    existing = GPExercise.query.filter_by(created_by=user.id, upload_submission_id=submission_id).first()
    if existing:
        return replay(existing)
    try:
        exercise, result = service.create_exercise(doc, user, submission_id=submission_id)
    except GPError as exc:
        db.session.rollback()
        payload = {k: v for k, v in exc.payload.items() if k in ('errors', 'warnings')}
        return _upload_error(exc.status, 'invalid_document', str(exc), **payload)
    except IntegrityError:
        db.session.rollback()
        existing = GPExercise.query.filter_by(created_by=user.id, upload_submission_id=submission_id).first()
        if not existing:
            logger.exception('Could not store GP upload')
            return _upload_error(500, 'server_error', 'Could not store the upload.')
        return replay(existing)
    logger.info('GP uploaded via API: %s by %s', exercise.code, user.username)
    return accepted(exercise, 201, result.warnings)


# Student routes register on the same blueprint.
from gp import student_routes  # noqa: E402,F401
