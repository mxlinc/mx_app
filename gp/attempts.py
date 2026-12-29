"""Student GP attempts: launch, check a question's answers, acknowledge, advance and complete.

The student fills every box of a question and presses Next; the server grades all unresolved
answers together. In a guided question (one with "steps") only the current step is graded, as soon
as the student fills it. Every graded try and its state change are saved in one transaction.

attempt.state = {
  "rev": int,                       # bumped on every change; stale clients get 409
  "question_index": int,
  "inputs": {input_id: {"status": "open"|"retry"|"resolved", "outcome",
                        "tries", "value", "wrong", "last"}},
  "question_done": bool,            # every answer resolved; waiting for Next to move on
  "feedback": {"items": [...]} | None,  # feedback panel to restore on refresh
}
"""

from datetime import datetime, timezone

from db import db
from models import GPAttempt, GPExercise, GPResponse, GPVersion, MyWorkList
from gp.grading import InvalidSubmission, evaluate_try, parse_submission
from gp.service import GPError
from gp.svg import sanitize_svg

STUDENT_ROLES = ('student_new', 'new')
PUBLIC_INPUT_KEYS = ('id', 'label', 'type', 'overlay', 'text_size')
PUBLIC_QUESTION_KEYS = ('id', 'instruction', 'hide_instruction', 'checklist', 'visual', 'content')


def _now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


# ── Public content ───────────────────────────────────────────────────────

def current_step(question, inputs):
    """Index of the first step with an unresolved input, or None when every step is resolved."""
    for index, step in enumerate(question['steps']):
        if any(inputs[input_id]['status'] != 'resolved' for input_id in step['inputs']):
            return index
    return None


def public_question(question, inputs):
    """Question content safe to send to students: no answers, hints or solutions.

    A later step's question can give away an earlier answer ("How many times does 3 go into 12?"),
    so ``ask`` is sent only for the steps the student has reached.
    """
    public = {key: question[key] for key in PUBLIC_QUESTION_KEYS if key in question}
    public['inputs'] = []
    for input_def in question['inputs']:
        item = {key: input_def[key] for key in PUBLIC_INPUT_KEYS if key in input_def}
        if 'options' in input_def:
            item['options'] = [{k: o[k] for k in ('id', 'label', 'region') if k in o} for o in input_def['options']]
        if 'steps' in question and input_def['type'] == 'integer':
            item['digits'] = max(len(str(answer)) for answer in input_def['answers'])  # check once this many are typed
        public['inputs'].append(item)
    if 'steps' in question:
        reached = current_step(question, inputs)
        public['steps'] = [step if reached is None or index <= reached else {k: v for k, v in step.items() if k != 'ask'}
                           for index, step in enumerate(question['steps'])]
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
                   'question_done': False, 'feedback': None},
        )
        db.session.add(attempt)
    elif attempt.state.get('pending'):
        # Attempts saved before answers were checked together: settle a revealed answer awaiting Next.
        state = dict(attempt.state)
        version = db.session.get(GPVersion, attempt.version_id)
        pending = state.pop('pending')
        state['inputs'] = {**state['inputs'], pending: {**state['inputs'][pending], 'status': 'resolved'}}
        state['question_done'] = _all_resolved(state, version.document['questions'][state['question_index']])
        state['feedback'] = None
        attempt.state = state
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
        'question': public_question(question, attempt.state['inputs']),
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


def _all_resolved(state, question):
    return not state.get('pending') and all(state['inputs'][i['id']]['status'] == 'resolved'
                                            for i in question['inputs'])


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


def _invalid(state, items):
    return {'ok': True, 'rev': state['rev'], **NOT_ADVANCED, 'result': {'status': 'invalid', 'items': items}}


def check(user, code, data):
    """Grade every unresolved answer of the current question at once (the student pressed Next).

    Each answer keeps its own single retry: correct answers lock, a first wrong answer gets its
    hint, and a second wrong answer is revealed with its solution. If any answer is empty or
    malformed nothing is graded and no try is used. A guided question grades only its current step,
    gives a second hint before revealing, and counts a repeated wrong answer as a new try.
    """
    exercise, attempt, work = _locked_attempt(user, code)
    version = db.session.get(GPVersion, attempt.version_id)
    questions = version.document['questions']
    batch_id = str(data.get('submission_id') or '').replace('-', '')[:32]
    if not batch_id:
        raise GPError(400, 'submission_id is required.')
    if GPResponse.query.filter_by(attempt_id=attempt.id, submission_id=f'{batch_id}:0').first():
        # Already saved; the response was lost. Reload to show the saved result.
        return {'ok': True, 'replayed': True, 'reload': True, 'rev': attempt.state['rev'], **NOT_ADVANCED}

    state = dict(attempt.state)
    if data.get('rev') != state['rev']:
        raise GPError(409, 'This practice changed in another window.', reload=True)
    question = questions[state['question_index']]
    if data.get('question_id') != question['id'] or state.get('question_done') or state.get('pending'):
        raise GPError(409, 'These answers cannot be changed now.', reload=True)
    answers = data.get('answers')
    if not isinstance(answers, dict):
        raise GPError(400, 'answers must be an object of input id to value.')

    guided = 'steps' in question
    open_inputs = [i for i in question['inputs'] if state['inputs'][i['id']]['status'] != 'resolved']
    if guided:
        step = question['steps'][current_step(question, state['inputs'])]
        open_inputs = [i for i in open_inputs if i['id'] in step['inputs']]
    invalid = []
    for input_def in open_inputs:
        entry = state['inputs'][input_def['id']]
        try:
            written = parse_submission(input_def, answers.get(input_def['id'])).written
        except InvalidSubmission as exc:
            invalid.append({'input': input_def['id'], 'guidance': exc.guidance})
            continue
        if not guided and entry['status'] == 'retry' and written == entry['last']:
            invalid.append({'input': input_def['id'], 'guidance': 'Change this answer to try again.'})
    if invalid:
        return _invalid(state, invalid)

    inputs = dict(state['inputs'])
    results, feedback, responses = {}, [], []
    for n, input_def in enumerate(open_inputs):
        input_id = input_def['id']
        entry = dict(inputs[input_id])
        raw = answers[input_id]
        try_number = entry['tries'] + 1
        result = evaluate_try(input_def, raw, try_number)
        graded = result.pop('grade')
        response = GPResponse(
            attempt_id=attempt.id, submission_id=f'{batch_id}:{n}', question_id=question['id'],
            input_id=input_id, try_number=try_number, submitted=raw,
            normalized=graded.value.normalized[:100], is_correct=graded.correct, created_at=_now(),
        )
        entry['tries'] = try_number
        if result['status'] == 'correct':
            response.outcome = result['outcome']
            entry.update(status='resolved', outcome=result['outcome'], value=raw)
        elif result['status'] == 'retry':
            response.mistake_code = result['hint']['code']
            response.feedback_shown = result['hint']['message']
            entry.update(status='retry', value=raw, last=graded.value.written,
                         wrong=raw if input_def['type'] == 'choice' else None)
            feedback.append({'kind': 'hint', 'input': input_id, 'message': result['hint']['message']})
        else:
            response.outcome = 'incorrect'
            response.revealed_answer = result['answer']
            response.feedback_shown = input_def['solution']
            entry.update(status='resolved', outcome='incorrect', value=answer_as_value(input_def, result['answer']))
            feedback.append({'kind': 'solution', 'input': input_id, 'answer': result['answer'],
                             'solution': result['solution']})
        inputs[input_id] = entry
        results[input_id] = result
        responses.append(response)

    state['inputs'] = inputs
    state['rev'] += 1
    state['question_done'] = _all_resolved(state, question)
    state['feedback'] = {'items': feedback or [{'kind': 'correct'}]}
    attempt.state = state  # a new dict, so the JSON column is saved
    attempt.last_activity_at = _now()
    db.session.add_all(responses)
    db.session.commit()
    result = {'status': 'graded', 'results': results, 'question_done': state['question_done'],
              'feedback': state['feedback']}
    if guided and not state['question_done']:
        reached = current_step(question, inputs)
        result['step'] = {'index': reached, 'ask': question['steps'][reached]['ask']}
    return _response_payload(exercise, attempt, NOT_ADVANCED, result)


def acknowledge(user, code, data):
    """Next after a question is fully resolved: move to the next question or complete the GP."""
    exercise, attempt, work = _locked_attempt(user, code)
    version = db.session.get(GPVersion, attempt.version_id)
    questions = version.document['questions']
    state = dict(attempt.state)
    if data.get('rev') != state['rev']:
        raise GPError(409, 'This practice changed in another window.', reload=True)
    if not state.get('question_done'):
        raise GPError(409, 'Answer every box first.', reload=True)
    state['rev'] += 1
    attempt.state = state
    flags = _advance(attempt, work, questions)
    attempt.state = dict(attempt.state)  # reassign so the JSON column is saved
    attempt.last_activity_at = _now()
    db.session.commit()
    return _response_payload(exercise, attempt, flags)


# ── Admin reset and reporting ────────────────────────────────────────────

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


def outcome_counts(attempt_id, question_ids=None):
    query = (db.session.query(GPResponse.outcome, db.func.count())
             .filter(GPResponse.attempt_id == attempt_id, GPResponse.outcome.isnot(None)))
    if question_ids is not None:
        query = query.filter(GPResponse.question_id.in_(question_ids))
    rows = query.group_by(GPResponse.outcome).all()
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


def result_label(attempt, document):
    """Admin summary: a score for ordinary questions, and only the answers shown for guided ones."""
    guided = [q for q in document['questions'] if 'steps' in q]
    scored = [q['id'] for q in document['questions'] if 'steps' not in q]
    labels = [score_label(outcome_counts(attempt.id, scored))] if scored else []
    if guided:
        counts = outcome_counts(attempt.id, [q['id'] for q in guided])
        if sum(counts.values()):
            labels.append(f"{counts['incorrect']} of {sum(len(q['inputs']) for q in guided)} guided answers shown")
    return ' · '.join(label for label in labels if label) or None
