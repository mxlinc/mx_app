"""Student GP attempts: launch, submit, acknowledge, advance and complete.

The server owns the attempt state. Every graded try and its state change are saved in one
transaction; the client mirrors the state using the result shapes from gp.grading.evaluate_try.

attempt.state = {
  "rev": int,                       # bumped on every change; stale clients get 409
  "question_index": int,
  "inputs": {input_id: {"status": "open"|"retry"|"revealed"|"resolved", "outcome",
                        "tries", "value", "wrong", "last"}},
  "pending": input_id | None,       # revealed answer awaiting Next
  "question_done": bool,            # every answer resolved; waiting for Next to move on
  "feedback": {...} | None,         # feedback panel to restore on refresh
}
"""

from datetime import datetime, timezone

from db import db
from models import GPAttempt, GPExercise, GPResponse, GPVersion, MyWorkList
from gp.grading import InvalidSubmission, evaluate_try, parse_submission
from gp.service import GPError
from gp.svg import sanitize_svg

STUDENT_ROLES = ('student_new', 'new')
PUBLIC_INPUT_KEYS = ('id', 'label', 'type', 'overlay')
PUBLIC_QUESTION_KEYS = ('id', 'instruction', 'input_sequence', 'visual', 'content')


def _now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


# ── Public content ───────────────────────────────────────────────────────

def public_question(question):
    """Question content safe to send to students: no answers, hints or solutions."""
    public = {key: question[key] for key in PUBLIC_QUESTION_KEYS if key in question}
    public['inputs'] = []
    for input_def in question['inputs']:
        item = {key: input_def[key] for key in PUBLIC_INPUT_KEYS if key in input_def}
        if 'options' in input_def:
            item['options'] = [{k: o[k] for k in ('id', 'label', 'region') if k in o} for o in input_def['options']]
        public['inputs'].append(item)
    return public


def question_svg(question):
    if 'visual' not in question:
        return None
    return sanitize_svg(question['visual']['svg'], scope=f"gp-{question['id']}").svg or None


def answer_as_value(input_def, answer):
    """The revealed answer in the widget's value format."""
    text = str(answer)
    if input_def['type'] == 'fraction':
        n, d = text.split('/')
        return {'n': n, 'd': d}
    if input_def['type'] == 'mixed':
        w, fraction = text.split(' ')
        n, d = fraction.split('/')
        return {'w': w, 'n': n, 'd': d}
    return text


def _fresh_inputs(question):
    return {i['id']: {'status': 'open', 'outcome': None, 'tries': 0, 'value': None, 'wrong': None, 'last': None}
            for i in question['inputs']}


def client_state(state):
    """State for the renderer (drops server-only keys)."""
    return {
        'inputs': {k: {key: v[key] for key in ('status', 'outcome', 'tries', 'value', 'wrong')}
                   for k, v in state['inputs'].items()},
        'pending': state['pending'],
        'question_done': bool(state.get('question_done')),
        'feedback': state['feedback'],
    }


# ── Launch ───────────────────────────────────────────────────────────────

class Blocked(Exception):
    """The student may not open this GP now; they are sent back to the assignment list."""


def _work_item(user, code):
    return MyWorkList.query.filter_by(user=user.username, item_code=code).first()


def current_attempt(user_id, exercise_id):
    return (GPAttempt.query.filter(GPAttempt.user_id == user_id, GPAttempt.exercise_id == exercise_id,
                                   GPAttempt.status != 'closed')
            .order_by(GPAttempt.id.desc()).first())


def launch(user, code):
    """Return the student's in-progress attempt, creating it (pinned to the latest version) on first launch."""
    if user.user_role not in STUDENT_ROLES:
        raise Blocked('Only students can open guided practice.')
    exercise = GPExercise.query.filter_by(code=code).first()
    work = _work_item(user, code)
    if not exercise or not work or work.status != 'assigned':
        raise Blocked('This practice is not assigned to you.')
    attempt = current_attempt(user.id, exercise.id)
    if attempt and attempt.status == 'completed':
        raise Blocked('This practice is already complete.')
    if not attempt:
        if not exercise.published_version_id:
            raise Blocked('This practice is not published yet.')
        version = db.session.get(GPVersion, exercise.published_version_id)
        attempt = GPAttempt(
            exercise_id=exercise.id, version_id=version.id, user_id=user.id, work_item_id=work.id,
            status='in_progress', started_at=_now(), last_activity_at=_now(),
            state={'rev': 0, 'question_index': 0, 'inputs': _fresh_inputs(version.document['questions'][0]),
                   'pending': None, 'question_done': False, 'feedback': None},
        )
        db.session.add(attempt)
    work.views = (work.views or 0) + 1
    db.session.commit()
    return exercise, attempt


def page_payload(exercise, attempt):
    version = db.session.get(GPVersion, attempt.version_id)
    questions = version.document['questions']
    question = questions[attempt.state['question_index']]
    return {
        'code': exercise.code,
        'title': version.document['title'],
        'total': len(questions),
        'index': attempt.state['question_index'],
        'question': public_question(question),
        'svg': question_svg(question),
        'state': client_state(attempt.state),
        'rev': attempt.state['rev'],
    }


# ── Submissions ──────────────────────────────────────────────────────────

def _locked_attempt(user, code):
    exercise = GPExercise.query.filter_by(code=code).first()
    if not exercise:
        raise GPError(404, 'Practice not found.')
    attempt = current_attempt(user.id, exercise.id)
    if not attempt:
        raise GPError(409, 'Open the practice from your assignments first.', reload=True)
    if db.engine.dialect.name == 'postgresql':
        attempt = GPAttempt.query.filter_by(id=attempt.id).with_for_update().one()
    work = db.session.get(MyWorkList, attempt.work_item_id) if attempt.work_item_id else None
    if attempt.status != 'in_progress' or not work or work.status != 'assigned':
        raise GPError(409, 'This practice is no longer open.', reload=True)
    return exercise, attempt, work


def _editable_ids(question, state):
    if state['pending']:
        return []
    inputs = state['inputs']
    retrying = [i['id'] for i in question['inputs'] if inputs[i['id']]['status'] == 'retry']
    if retrying:
        return retrying
    open_ids = [i['id'] for i in question['inputs'] if inputs[i['id']]['status'] != 'resolved']
    return open_ids[:1] if question.get('input_sequence') == 'strict' else open_ids


def _replay(attempt, response, version):
    """Rebuild the result of an already-saved submission (network retry)."""
    question = next(q for q in version.document['questions'] if q['id'] == response.question_id)
    input_def = next(i for i in question['inputs'] if i['id'] == response.input_id)
    if response.is_correct:
        return {'status': 'correct', 'outcome': response.outcome}
    if response.try_number == 1:
        return {'status': 'retry', 'hint': {'code': response.mistake_code, 'message': response.feedback_shown}}
    return {'status': 'revealed', 'outcome': 'incorrect', 'answer': response.revealed_answer,
            'solution': input_def['solution']}


def _all_resolved(state, question):
    return not state['pending'] and all(state['inputs'][i['id']]['status'] == 'resolved' for i in question['inputs'])


def _advance(attempt, work, questions):
    """Move to the next question, or complete the attempt after the last one."""
    state = attempt.state
    state['question_done'] = False
    if state['question_index'] + 1 >= len(questions):
        attempt.status = 'completed'
        attempt.completed_at = _now()
        work.status = 'done'
        work.last_updated = _now()
        return {'question_complete': True, 'completed': True}
    state['question_index'] += 1
    state['inputs'] = _fresh_inputs(questions[state['question_index']])
    state['feedback'] = None
    return {'question_complete': True, 'completed': False}


NOT_ADVANCED = {'question_complete': False, 'completed': False}


def _response_payload(exercise, attempt, flags, result=None):
    payload = {'ok': True, 'rev': attempt.state['rev'], **flags}
    if result is not None:
        payload['result'] = result
    if flags['question_complete'] and not flags['completed']:
        payload['next'] = page_payload(exercise, attempt)
    return payload


def submit(user, code, data):
    exercise, attempt, work = _locked_attempt(user, code)
    version = db.session.get(GPVersion, attempt.version_id)
    questions = version.document['questions']
    submission_id = str(data.get('submission_id') or '')[:36]
    if not submission_id:
        raise GPError(400, 'submission_id is required.')

    previous = GPResponse.query.filter_by(attempt_id=attempt.id, submission_id=submission_id).first()
    if previous:
        return {'ok': True, 'replayed': True, 'reload': True, 'rev': attempt.state['rev'],
                'question_complete': False, 'completed': False, 'result': _replay(attempt, previous, version)}

    state = dict(attempt.state)
    if data.get('rev') != state['rev']:
        raise GPError(409, 'This practice changed in another window.', reload=True)
    question = questions[state['question_index']]
    input_id = data.get('input_id')
    if data.get('question_id') != question['id'] or input_id not in _editable_ids(question, state):
        raise GPError(409, 'That answer cannot be changed now.', reload=True)
    input_def = next(i for i in question['inputs'] if i['id'] == input_id)
    entry = dict(state['inputs'][input_id])
    raw = data.get('raw')

    if entry['tries'] == 1:
        try:
            if parse_submission(input_def, raw).written == entry['last']:
                return {'ok': True, 'rev': state['rev'], 'question_complete': False, 'completed': False,
                        'result': {'status': 'invalid', 'guidance': 'Change your answer to try again.',
                                   'incomplete': False}}
        except InvalidSubmission:
            pass

    try_number = entry['tries'] + 1
    result = evaluate_try(input_def, raw, try_number)
    if result['status'] == 'invalid':
        return {'ok': True, 'rev': state['rev'], 'question_complete': False, 'completed': False, 'result': result}

    graded = result.pop('grade')
    response = GPResponse(
        attempt_id=attempt.id, submission_id=submission_id, question_id=question['id'], input_id=input_id,
        try_number=try_number, submitted=raw, normalized=graded.value.normalized[:100],
        is_correct=graded.correct, created_at=_now(),
    )
    entry['tries'] = try_number
    if result['status'] == 'correct':
        response.outcome = result['outcome']
        entry.update(status='resolved', outcome=result['outcome'], value=raw)
        state['feedback'] = {'kind': 'correct', 'input': input_id}
    elif result['status'] == 'retry':
        response.mistake_code = result['hint']['code']
        response.feedback_shown = result['hint']['message']
        entry.update(status='retry', value=raw, last=graded.value.written,
                     wrong=raw if input_def['type'] == 'choice' else None)
        state['feedback'] = {'kind': 'hint', 'input': input_id, 'message': result['hint']['message']}
    else:
        response.outcome = 'incorrect'
        response.revealed_answer = result['answer']
        response.feedback_shown = input_def['solution']
        entry.update(status='revealed', outcome='incorrect', value=answer_as_value(input_def, result['answer']))
        state['pending'] = input_id
        state['feedback'] = {'kind': 'solution', 'input': input_id, 'answer': result['answer'],
                             'solution': result['solution']}

    state['inputs'] = {**state['inputs'], input_id: entry}
    state['rev'] += 1
    if _all_resolved(state, question):
        # The last answer was correct: wait for Next before moving on.
        state['question_done'] = True
        result['question_done'] = True
    attempt.state = state  # a new dict, so the JSON column is saved
    attempt.last_activity_at = _now()
    db.session.add(response)
    db.session.commit()
    return _response_payload(exercise, attempt, NOT_ADVANCED, result)


def acknowledge(user, code, data):
    """Next: after a revealed answer, or at the end of a question."""
    exercise, attempt, work = _locked_attempt(user, code)
    version = db.session.get(GPVersion, attempt.version_id)
    questions = version.document['questions']
    state = dict(attempt.state)
    if data.get('rev') != state['rev']:
        if data.get('rev') == state['rev'] - 1 and not state['pending'] and not state.get('question_done'):
            # The acknowledgement was saved but its response was lost; report the current state.
            return {'ok': True, 'replayed': True, 'reload': True, 'rev': state['rev'],
                    'question_complete': False, 'completed': False}
        raise GPError(409, 'This practice changed in another window.', reload=True)
    if state['pending']:
        pending = state['pending']
        state['inputs'] = {**state['inputs'], pending: {**state['inputs'][pending], 'status': 'resolved'}}
        state['pending'] = None
        state['feedback'] = None
    elif not state.get('question_done'):
        raise GPError(409, 'There is nothing to acknowledge.', reload=True)
    state['rev'] += 1
    attempt.state = state
    # Next after the question's final answer (revealed or correct) moves on in one click.
    flags = (_advance(attempt, work, questions)
             if _all_resolved(state, questions[state['question_index']]) else NOT_ADVANCED)
    attempt.state = dict(attempt.state)  # reassign so the JSON column is saved
    attempt.last_activity_at = _now()
    db.session.commit()
    return _response_payload(exercise, attempt, flags)


# ── Reporting ────────────────────────────────────────────────────────────

def reset_for_student(student, exercise):
    """Give a student a fresh opportunity: close the current attempt and reassign the GP.

    History is kept: the closed attempt and its responses stay visible on the attempt page.
    The next launch creates a new attempt pinned to the latest published version.
    """
    work = MyWorkList.query.filter_by(user=student.username, item_code=exercise.code).first()
    if not work:
        raise GPError(404, 'This GP is not assigned to the student.')
    attempt = current_attempt(student.id, exercise.id)
    if attempt:
        attempt.status = 'closed'
        attempt.closed_at = _now()
    work.status = 'assigned'
    work.last_updated = _now()
    db.session.commit()
    return attempt


def outcome_counts(attempt_id):
    rows = (db.session.query(GPResponse.outcome, db.func.count())
            .filter(GPResponse.attempt_id == attempt_id, GPResponse.outcome.isnot(None))
            .group_by(GPResponse.outcome).all())
    counts = {'independent': 0, 'assisted': 0, 'incorrect': 0}
    counts.update({outcome: count for outcome, count in rows})
    return counts


def progress_label(attempt, total):
    if not attempt:
        return 'Not started'
    if attempt.status == 'completed':
        return 'Completed'
    return f"Q{attempt.state['question_index'] + 1} of {total}"


def score_label(counts):
    """'I 5 (63%) · A 2 (25%) · X 1 (13%) of 8', or None before the first resolution."""
    resolved = sum(counts.values())
    if not resolved:
        return None
    pct = lambda n: round(100 * n / resolved)  # noqa: E731
    return (f"I {counts['independent']} ({pct(counts['independent'])}%) · "
            f"A {counts['assisted']} ({pct(counts['assisted'])}%) · "
            f"X {counts['incorrect']} ({pct(counts['incorrect'])}%) of {resolved}")
