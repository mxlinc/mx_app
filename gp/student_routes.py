"""Student GP player: /gp/execute and its submit / next APIs."""

from flask import jsonify, make_response, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy.exc import IntegrityError

from db import db
from gp import attempts
from gp.routes import gp_bp
from gp.service import GPError


def _no_store(response):
    # Keeps completed attempts out of the back/forward cache.
    response.headers['Cache-Control'] = 'no-store'
    return response


@gp_bp.get('/gp/execute')
@login_required
def gp_execute():
    code = request.args.get('gp', '')
    try:
        exercise, attempt = attempts.launch(current_user, code)
    except attempts.Blocked:
        db.session.rollback()
        return _no_store(redirect(url_for('lms.student_home_new')))
    payload = attempts.page_payload(exercise, attempt)
    return _no_store(make_response(render_template('gp_play.html', payload=payload,
                                                   back_url=url_for('lms.student_home_new'))))


def _student_api(handler):
    if not current_user.is_authenticated or current_user.user_role not in attempts.STUDENT_ROLES:
        return jsonify({'ok': False, 'error': 'Forbidden'}), 403
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not isinstance(data.get('gp'), str):
        return jsonify({'ok': False, 'error': 'Send a JSON object with "gp".'}), 400
    try:
        return jsonify(handler(current_user, data['gp'], data))
    except GPError as exc:
        db.session.rollback()
        return jsonify(exc.payload), exc.status
    except IntegrityError:
        # A concurrent request saved the same try first.
        db.session.rollback()
        return jsonify({'ok': False, 'error': 'This practice changed in another window.', 'reload': True}), 409


@gp_bp.post('/gp/api/play/submit')
def gp_play_submit():
    return _student_api(attempts.submit)


@gp_bp.post('/gp/api/play/next')
def gp_play_next():
    return _student_api(attempts.acknowledge)
