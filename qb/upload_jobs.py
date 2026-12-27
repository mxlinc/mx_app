"""Authenticated question-upload submissions and client-driven processing."""

import hashlib
import hmac
import logging
import math
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from functools import wraps

from flask import Blueprint, abort, current_app, jsonify, render_template, request, session
from flask_login import current_user, login_required
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from db import db
from models import QuestionUploadJob, QuestionUploadToken, UserTable
from qb.question_upload import (
    MAX_ARCHIVE_BYTES, MAX_FILE_BYTES, MAX_QUESTIONS, UploadError,
    attach_image, image_references, read_archive, read_text, remove_uncommitted_image,
)
from qb.questions import _parse_mixed_upload, process_mixed_blocks

logger = logging.getLogger(__name__)
upload_jobs_bp = Blueprint('upload_jobs', __name__)
MAX_PENDING_JOBS = 20
MAX_SUBMISSIONS_PER_MINUTE = 10
SUBMISSION_LOCK = 1836609537
PROCESSING_LOCK = 1836609538
QUESTION_PAUSE_SECONDS = 10
def _error(code, message, status):
    return jsonify({'error': {'code': code, 'message': message}}), status


def _admin_required(function):
    @wraps(function)
    @login_required
    def wrapped(*args, **kwargs):
        if not current_user.is_active or current_user.user_role not in ('admin', 'admin_new'):
            abort(403)
        return function(*args, **kwargs)
    return wrapped


def _csrf_token():
    if 'upload_csrf' not in session:
        session['upload_csrf'] = secrets.token_urlsafe(32)
    return session['upload_csrf']


def _check_csrf():
    expected = session.get('upload_csrf', '')
    supplied = request.form.get('csrf_token', '')
    if not expected or not hmac.compare_digest(expected, supplied):
        abort(403)


def _acceptance(job, status):
    return jsonify({'submission_id': job.submission_id, 'job_id': job.id, 'status': 'submitted'}), status


def _rate_limited(message):
    response = jsonify({'error': {'code': 'rate_limited', 'message': message}})
    response.status_code = 429
    response.headers['Retry-After'] = '60'
    return response


def _token_user():
    authorization = request.headers.get('Authorization', '')
    if not authorization.startswith('Bearer ') or len(authorization) > 256:
        return None
    token_hash = hashlib.sha256(authorization[7:].encode('utf-8')).hexdigest()
    token = QuestionUploadToken.query.filter_by(token_hash=token_hash, revoked_at=None).first()
    user = db.session.get(UserTable, token.user_id) if token else None
    if not user or not user.is_active or user.user_role not in ('admin', 'admin_new'):
        return None
    return user


def _utc_now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


@upload_jobs_bp.get('/api/question-upload-capabilities')
def upload_capabilities():
    user = _token_user()
    if not user:
        return _error('unauthorized', 'A valid upload token is required.', 401)
    return jsonify({
        'version': 1,
        'owner_id': user.id,
        'zip': True,
        'feedback_types': ['MCQ', 'MR', 'FILL', 'MHS'],
        'fill_response_types': ['fraction', 'simplest_fraction'],
    })


@upload_jobs_bp.post('/api/question-upload-jobs')
def submit_upload():
    user = _token_user()
    if not user:
        return _error('unauthorized', 'A valid upload token is required.', 401)

    try:
        submission_id = str(uuid.UUID(request.headers.get('Idempotency-Key', '')))
    except ValueError:
        return _error('invalid_submission_id', 'Idempotency-Key must be a UUID.', 400)
    if request.content_length is not None and request.content_length > MAX_ARCHIVE_BYTES + 65536:
        return _error('file_too_large', 'File exceeds the upload limit.', 413)
    if set(request.files.keys()) != {'file'} or len(request.files.getlist('file')) != 1 or request.form:
        return _error('invalid_file', 'Submit exactly one file and no other fields.', 400)
    file = request.files['file']
    filename = file.filename or ''
    is_zip = filename.lower().endswith('.zip')
    if not is_zip and not filename.lower().endswith('.txt'):
        return _error('invalid_file', 'A UTF-8 .txt file or ZIP archive is required.', 400)
    max_bytes = MAX_ARCHIVE_BYTES if is_zip else MAX_FILE_BYTES
    if request.content_length is not None and request.content_length > max_bytes + 65536:
        return _error('file_too_large', 'File exceeds the upload limit.', 413)
    content = file.stream.read(max_bytes + 1)
    if len(content) > max_bytes:
        return _error('file_too_large', 'File exceeds the upload limit.', 413)
    digest = hashlib.sha256(content).hexdigest()
    if db.engine.dialect.name == 'postgresql':
        db.session.execute(text('SELECT pg_advisory_xact_lock(:key)'), {'key': SUBMISSION_LOCK})
    existing = QuestionUploadJob.query.filter_by(user_id=user.id, submission_id=submission_id).first()
    if existing:
        if existing.file_hash != digest:
            return _error('submission_conflict', 'Submission ID already used for a different file.', 409)
        return _acceptance(existing, 200)
    try:
        text_content = read_archive(content) if is_zip else read_text(content)
    except UploadError as exc:
        return _error('invalid_file', str(exc), 400)
    blocks = _parse_mixed_upload(text_content)
    if not content or not blocks:
        return _error('invalid_file', 'File must contain question= blocks.', 400)
    if len(blocks) > MAX_QUESTIONS:
        return _error('too_many_questions', 'A file may contain at most 50 questions.', 400)
    pending = QuestionUploadJob.query.filter(QuestionUploadJob.status.in_(['queued', 'running'])).count()
    if pending >= MAX_PENDING_JOBS:
        return _rate_limited('The upload queue is full; try again later.')
    now = _utc_now()
    recent = QuestionUploadJob.query.filter(
        QuestionUploadJob.user_id == user.id,
        QuestionUploadJob.created_at >= now - timedelta(minutes=1),
    ).count()
    if recent >= MAX_SUBMISSIONS_PER_MINUTE:
        return _rate_limited('Too many submissions; try again later.')
    job = QuestionUploadJob(
        id=str(uuid.uuid4()), user_id=user.id, submission_id=submission_id,
        file_hash=digest, filename=file.filename.replace('\\', '/').split('/')[-1][:255],
        content=text_content, archive=content if is_zip else None,
        total=len(blocks), status='queued', results=[], created_at=now,
    )
    db.session.add(job)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        existing = QuestionUploadJob.query.filter_by(user_id=user.id, submission_id=submission_id).first()
        if not existing:
            logger.exception('Could not persist upload job')
            return _error('server_error', 'Could not submit upload.', 500)
        if existing.file_hash != digest:
            return _error('submission_conflict', 'Submission ID already used for a different file.', 409)
        return _acceptance(existing, 200)
    return _acceptance(job, 202)


@upload_jobs_bp.route('/admin/question-upload-tokens', methods=['GET', 'POST'])
@_admin_required
def tokens():
    if not current_app.secret_key or current_app.secret_key == 'devsecret':
        abort(503, 'Upload token management requires a non-default SECRET_KEY.')
    new_token = None
    error = None
    if request.method == 'POST':
        _check_csrf()
        action = request.form.get('action')
        if action == 'create':
            label = request.form.get('label', '').strip()
            if not label or len(label) > 100:
                error = 'Enter a label of up to 100 characters.'
            else:
                new_token = secrets.token_urlsafe(32)
                db.session.add(QuestionUploadToken(
                    user_id=current_user.id, label=label,
                    token_hash=hashlib.sha256(new_token.encode('utf-8')).hexdigest(),
                ))
                db.session.commit()
        elif action == 'revoke':
            token_id = request.form.get('token_id', type=int)
            token = QuestionUploadToken.query.filter_by(id=token_id, user_id=current_user.id).first_or_404()
            token.revoked_at = _utc_now()
            db.session.commit()
        else:
            abort(400)
    tokens_list = QuestionUploadToken.query.filter_by(user_id=current_user.id).order_by(
        QuestionUploadToken.created_at.desc()
    ).all()
    response = current_app.make_response(render_template(
        'question_upload_tokens.html', tokens=tokens_list, new_token=new_token,
        error=error, csrf_token=_csrf_token(),
    ))
    response.headers['Cache-Control'] = 'no-store'
    return response


@upload_jobs_bp.get('/admin/question-upload-jobs')
@_admin_required
def jobs():
    jobs_list = QuestionUploadJob.query.order_by(QuestionUploadJob.created_at.desc()).limit(100).all()
    return render_template('question_upload_jobs.html', jobs=jobs_list)


def _job_response(job, result=None):
    payload = {
        'job_id': job.id, 'status': job.status, 'processed': len(job.results),
        'total': job.total, 'results': job.results,
    }
    if result is not None:
        payload['result'] = result
    return jsonify(payload)


def _processing_lock_response():
    if db.engine.dialect.name == 'postgresql':
        locked = db.session.execute(
            text('SELECT pg_try_advisory_xact_lock(:key)'), {'key': PROCESSING_LOCK}
        ).scalar()
        if not locked:
            response = _rate_limited('Another question is being processed; try again later.')
            response.headers['Retry-After'] = str(QUESTION_PAUSE_SECONDS)
            return response
    return None


def _processing_pause_response():
    last_processed = db.session.query(db.func.max(QuestionUploadJob.updated_at)).filter(
        QuestionUploadJob.status.in_(['running', 'completed', 'partially_failed', 'failed'])
    ).scalar()
    if last_processed:
        elapsed = (_utc_now() - last_processed).total_seconds()
        if elapsed < QUESTION_PAUSE_SECONDS:
            response = _rate_limited('Wait before processing the next question.')
            response.headers['Retry-After'] = str(math.ceil(QUESTION_PAUSE_SECONDS - elapsed))
            return response
    return None


@upload_jobs_bp.get('/api/question-upload-jobs/<job_id>')
def job_status(job_id):
    user = _token_user()
    if not user:
        return _error('unauthorized', 'A valid upload token is required.', 401)
    job = QuestionUploadJob.query.filter_by(id=job_id, user_id=user.id).first()
    if not job:
        return _error('not_found', 'Upload job not found.', 404)
    return _job_response(job)


@upload_jobs_bp.post('/api/question-upload-jobs/<job_id>/questions/<int:number>')
def process_question(job_id, number):
    user = _token_user()
    if not user:
        return _error('unauthorized', 'A valid upload token is required.', 401)
    image_file = None
    commit_started = False
    try:
        busy = _processing_lock_response()
        if busy:
            return busy
        job = QuestionUploadJob.query.filter_by(id=job_id, user_id=user.id).with_for_update().first()
        if not job:
            return _error('not_found', 'Upload job not found.', 404)
        if number < 1 or number > job.total:
            return _error('invalid_question', 'Question number is outside this job.', 400)
        if number <= len(job.results):
            return _job_response(job, job.results[number - 1])
        if number != len(job.results) + 1 or job.status not in ('queued', 'running'):
            return _error('out_of_order', 'Questions must be processed in order.', 409)
        paused = _processing_pause_response()
        if paused:
            return paused

        result = process_mixed_blocks(
            [_parse_mixed_upload(job.content)[number - 1]], commit=False, archive_input=bool(job.archive),
        )[0]
        result['n'] = number
        if result['ok']:
            reference = image_references(job.content)[number - 1]
            image_file = attach_image(result, reference, job.archive)
        if not result['ok']:
            # Validation can roll back and release both locks.
            busy = _processing_lock_response()
            if busy:
                return busy
            job = QuestionUploadJob.query.filter_by(id=job_id, user_id=user.id).with_for_update().first()
            if not job:
                return _error('not_found', 'Upload job not found.', 404)
            if number <= len(job.results):
                return _job_response(job, job.results[number - 1])
            if number != len(job.results) + 1:
                return _error('out_of_order', 'Questions must be processed in order.', 409)
            paused = _processing_pause_response()
            if paused:
                return paused
        job.results = [*job.results, result]
        job.updated_at = _utc_now()
        if len(job.results) == job.total:
            failures = sum(not item['ok'] for item in job.results)
            job.status = 'completed' if not failures else ('failed' if failures == job.total else 'partially_failed')
            job.archive = None
        else:
            job.status = 'running'
        commit_started = True
        db.session.commit()
        return _job_response(job, result)
    except Exception:
        db.session.rollback()
        if image_file and not commit_started:
            remove_uncommitted_image(image_file)
        logger.exception('Could not process question %s in job %s', number, job_id)
        return _error('processing_error', 'Could not process question; retry the same number.', 500)
