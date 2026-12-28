import copy
import json
import unittest
import uuid
from pathlib import Path

from flask import Flask, g
from flask_login import LoginManager

from db import db
from gp.attempts import outcome_counts, score_label
from gp.routes import gp_bp
from lms import lms_bp
from models import AUnit, GPAttempt, GPExercise, GPResponse, MyWorkList, UserTable
from qb import qb_bp, question_bp

EXAMPLE = json.loads((Path(__file__).resolve().parents[1] / 'Client' / 'GP_EXAMPLE.json').read_text(encoding='utf-8'))
GUIDED = {'Q02'}
CORRECT = {
    'Q01': [('triangle', '36'), ('rectangle', '60'), ('total', '96')],
    'Q02': [('q_tens', '1'), ('product1', '12'), ('bring_down', '36'), ('q_ones', '3'), ('product2', '36'), ('remainder', '0')],
    'Q03': [('where', 'B'), ('as_fraction', {'n': '5', 'd': '4'}), ('as_mixed', {'w': '1', 'n': '1', 'd': '4'})],
    'Q04': [('first_error', 's2'), ('pct', '60'), ('result', '12')],
}


class GPStudentTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__, template_folder=str(Path(__file__).resolve().parents[1] / 'templates'))
        self.app.config.update(
            TESTING=True, SECRET_KEY='gp-student-test-only', SQLALCHEMY_DATABASE_URI='sqlite://',
            SQLALCHEMY_ENGINE_OPTIONS={'execution_options': {'schema_translate_map': {GPExercise.__table__.schema: None}}},
        )
        db.init_app(self.app)
        login_manager = LoginManager(self.app)
        login_manager.user_loader(lambda user_id: db.session.get(UserTable, int(user_id)))
        for blueprint in (gp_bp, lms_bp, qb_bp, question_bp):
            self.app.register_blueprint(blueprint)
        self.context = self.app.app_context()
        self.context.push()
        db.metadata.create_all(db.engine)
        self.admin = UserTable(username='admin', user_role='admin_new')
        self.student = UserTable(username='kid', user_role='student_new', full_name='Kid')
        self.other = UserTable(username='other', user_role='student_new')
        db.session.add_all([self.admin, self.student, self.other, AUnit(au_name='Unit A', au_content='GP-0001')])
        db.session.commit()
        self.client = self.app.test_client()
        self.login(self.admin)
        self.client.post('/gp/api/upload', json={'document': EXAMPLE})
        self.client.post('/gp/api/GP-0001/publish', json={})
        self.work = MyWorkList(user='kid', au_name='Unit A', item_code='GP-0001', status='assigned', user_id=self.student.id)
        db.session.add(self.work)
        db.session.commit()
        self.login(self.student)
        self.rev = 0

    def tearDown(self):
        db.session.remove()
        db.engine.dispose()
        self.context.pop()

    def login(self, user):
        # Flask-Login caches the user on g, which lives on the test's long-lived app context.
        g.pop('_login_user', None)
        with self.client.session_transaction() as session:
            session['_user_id'] = str(user.id)
            session['_fresh'] = True

    def launch(self):
        return self.client.get('/gp/execute?gp=GP-0001')

    def check(self, question_id, answers, submission_id=None, rev=None):
        response = self.client.post('/gp/api/play/check', json={
            'gp': 'GP-0001', 'question_id': question_id, 'answers': answers,
            'submission_id': submission_id or str(uuid.uuid4()), 'rev': self.rev if rev is None else rev,
        })
        if response.status_code == 200:
            self.rev = response.json['rev']
        return response

    def next(self):
        response = self.client.post('/gp/api/play/next', json={'gp': 'GP-0001', 'rev': self.rev})
        if response.status_code == 200:
            self.rev = response.json['rev']
        return response

    def answer_question(self, question_id):
        """Answer every input correctly (all at once, or step by step when guided), then press Next."""
        pairs = CORRECT[question_id]
        batches = [[pair] for pair in pairs] if question_id in GUIDED else [pairs]
        last = None
        for batch in batches:
            last = self.check(question_id, dict(batch))
            statuses = {k: v['status'] for k, v in last.json['result']['results'].items()}
            self.assertEqual(statuses, {input_id: 'correct' for input_id, _ in batch}, question_id)
        self.assertTrue(last.json['result']['question_done'])
        self.assertFalse(last.json['question_complete'])  # waits for Next
        return self.next()

    def attempt(self):
        return GPAttempt.query.filter_by(user_id=self.student.id).one()

    def test_launch_pins_version_and_sends_no_private_content(self):
        page = self.launch()
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.headers['Cache-Control'], 'no-store')
        html = page.get_data(as_text=True)
        for private in ('"answers"', '"hints"', '"solution"', '"default_hint"', 'A triangle covers half'):
            self.assertNotIn(private, html)
        self.assertIn('Question 1 of 4', html)
        self.launch()
        attempt = self.attempt()
        self.assertEqual((attempt.version_id, db.session.get(MyWorkList, self.work.id).views), (1, 2))

    def test_unassigned_or_other_students_are_blocked(self):
        self.login(self.other)
        self.assertEqual(self.launch().status_code, 302)
        self.assertEqual(self.check('Q01', dict(CORRECT['Q01'])).status_code, 409)
        self.login(self.student)
        self.work.status = 'future'
        db.session.commit()
        self.assertEqual(self.launch().status_code, 302)
        self.assertEqual(GPAttempt.query.count(), 0)

    def test_check_at_end_grades_all_answers_with_one_retry_each(self):
        self.launch()
        incomplete = self.check('Q01', {'triangle': '36', 'rectangle': '', 'total': '96'})
        self.assertEqual(incomplete.json['result']['status'], 'invalid')
        self.assertEqual(GPResponse.query.count(), 0)  # nothing graded, no try used

        first = self.check('Q01', {'triangle': '72', 'rectangle': '60', 'total': '1'}).json['result']
        statuses = {k: v['status'] for k, v in first['results'].items()}
        self.assertEqual(statuses, {'triangle': 'retry', 'rectangle': 'correct', 'total': 'retry'})
        self.assertEqual(first['results']['triangle']['hint']['code'], 'HALF')
        self.assertFalse(first['question_done'])

        unchanged = self.check('Q01', {'triangle': '72', 'total': '2'}).json['result']
        self.assertEqual(unchanged, {'status': 'invalid', 'items': [{'input': 'triangle', 'guidance': 'Change this answer to try again.'}]})

        submission = str(uuid.uuid4())
        second = self.check('Q01', {'triangle': '36', 'total': '2'}, submission_id=submission).json['result']
        self.assertEqual(second['results']['triangle']['outcome'], 'assisted')
        self.assertEqual((second['results']['total']['status'], second['results']['total']['answer']), ('revealed', 96))
        self.assertTrue(second['question_done'])
        replay = self.check('Q01', {'triangle': '36', 'total': '2'}, submission_id=submission, rev=0)
        self.assertTrue(replay.json['replayed'])
        self.assertEqual(GPResponse.query.count(), 5)
        self.assertEqual(self.check('Q01', {'total': '96'}, rev=0).status_code, 409)  # stale tab

        self.assertIn('"question_done": true', self.launch().get_data(as_text=True))  # restored on refresh
        self.assertEqual(self.next().json['next']['index'], 1)
        self.assertEqual(outcome_counts(self.attempt().id), {'independent': 1, 'assisted': 1, 'incorrect': 1})
        self.assertIn('In Progress [2 of 4]', self.client.get('/student-new').get_data(as_text=True))

    def test_guided_question_gives_two_hints_then_the_answer(self):
        self.launch()
        self.answer_question('Q01')
        # Only the current step is graded; later boxes are ignored until their turn.
        first = self.check('Q02', {'q_tens': '5', 'product1': '12'}).json['result']
        self.assertEqual(list(first['results']), ['q_tens'])
        self.assertEqual(first['results']['q_tens']['hint']['code'], 'OVERESTIMATE')
        # The same wrong answer counts as a new try and earns the stronger hint.
        second = self.check('Q02', {'q_tens': '5'}).json['result']['results']['q_tens']
        self.assertEqual((second['status'], second['hint']['message']),
                         ('retry', '$12 \\times 1 = 12$, and $12 \\times 2 = 24$ is too big.'))
        third = self.check('Q02', {'q_tens': '5'}).json['result']
        self.assertEqual((third['results']['q_tens']['status'], third['results']['q_tens']['answer']), ('revealed', 1))
        self.assertEqual(third['step'], {'index': 1, 'ask': 'What do you get?\n12 × 1 = ?'})
        saved = GPResponse.query.filter_by(input_id='q_tens').order_by(GPResponse.try_number).all()
        self.assertEqual([(r.try_number, r.mistake_code, r.outcome) for r in saved],
                         [(1, 'OVERESTIMATE', None), (2, 'OVERESTIMATE', None), (3, None, 'incorrect')])

        self.login(self.admin)
        work = self.client.get(f'/unit/api/finetune-work?student_id={self.student.id}').json
        self.assertEqual(work['units'][0]['items'][0]['score'],
                         'I 3 (100%) · A 0 (0%) · X 0 (0%) of 3 · 1 of 6 guided answers shown')

    def test_guided_steps_send_each_question_only_when_reached(self):
        self.launch()
        page = self.answer_question('Q01').json['next']['question']
        self.assertEqual(['ask' in step for step in page['steps']], [True] + [False] * 5)
        self.assertEqual([i['digits'] for i in page['inputs']], [1, 2, 2, 1, 2, 1])
        self.check('Q02', {'q_tens': '1'})
        html = self.launch().get_data(as_text=True)
        self.assertIn('How many times does 12 go into 15?', html)
        self.assertNotIn('go into 36', html)

    def test_reset_keeps_history_and_starts_a_fresh_attempt_on_the_latest_version(self):
        self.launch()
        for question_id in ('Q01', 'Q02', 'Q03', 'Q04'):
            self.answer_question(question_id)
        first = self.attempt()
        self.assertEqual(self.client.post('/gp/api/admin/reset', json={'student_id': self.student.id, 'gp': 'GP-0001'}).status_code, 403)

        self.login(self.admin)
        self.client.post('/gp/api/GP-0001/draft', json={'document': EXAMPLE})
        self.client.post('/gp/api/GP-0001/publish', json={})
        work = self.client.get(f'/unit/api/finetune-work?student_id={self.student.id}').json
        self.assertTrue(work['units'][0]['items'][0]['can_reset'])
        reset = self.client.post('/gp/api/admin/reset', json={'student_id': self.student.id, 'gp': 'GP-0001'})
        self.assertEqual(reset.json['closed_attempt'], first.id)
        self.assertEqual(db.session.get(MyWorkList, self.work.id).status, 'assigned')

        self.login(self.student)
        self.assertNotIn('GP-0001', self.client.get('/student-new/submissions').get_data(as_text=True))
        self.assertIn('Not Started', self.client.get('/student-new').get_data(as_text=True))
        self.assertEqual(self.launch().status_code, 200)
        attempts = GPAttempt.query.filter_by(user_id=self.student.id).order_by(GPAttempt.id).all()
        self.assertEqual([(a.status, a.version_id) for a in attempts], [('closed', 1), ('in_progress', 2)])
        self.assertEqual(GPResponse.query.filter_by(attempt_id=first.id).count(), 15)  # history kept

        self.rev = 0
        self.check('Q01', dict(CORRECT['Q01']))
        self.login(self.admin)
        self.client.post('/gp/api/admin/reset', json={'student_id': self.student.id, 'gp': 'GP-0001'})  # in progress
        history = self.client.get(f'/gp/admin/attempts?student={self.student.id}&gp=GP-0001').get_data(as_text=True)
        self.assertEqual(history.count('(closed)'), 2)

    def test_completion_publishing_and_reporting(self):
        self.launch()
        self.answer_question('Q01')
        edited = copy.deepcopy(EXAMPLE)
        edited['questions'][1]['instruction'] = 'Changed in version 2.'
        self.login(self.admin)
        self.client.post('/gp/api/GP-0001/draft', json={'document': edited})
        self.client.post('/gp/api/GP-0001/publish', json={})
        self.login(self.student)
        self.assertNotIn('Changed in version 2.', self.launch().get_data(as_text=True))  # still pinned to v1

        self.answer_question('Q02')
        self.answer_question('Q03')
        final = self.answer_question('Q04')
        self.assertTrue(final.json['completed'])
        self.assertEqual((self.attempt().status, db.session.get(MyWorkList, self.work.id).status), ('completed', 'done'))
        self.assertEqual(self.launch().status_code, 302)
        self.assertNotIn('GP-0001', self.client.get('/student-new').get_data(as_text=True))
        submissions = self.client.get('/student-new/submissions').get_data(as_text=True)
        self.assertIn('GP-0001', submissions)
        self.assertEqual(submissions.count('Complete</td>'), 2)

        self.login(self.admin)
        work = self.client.get(f'/unit/api/finetune-work?student_id={self.student.id}').json
        row = work['units'][0]['items'][0]
        self.assertEqual((row['type'], row['progress']), ('gp', 'Completed'))
        self.assertEqual(row['score'], 'I 9 (100%) · A 0 (0%) · X 0 (0%) of 9 · 0 of 6 guided answers shown')
        self.assertEqual(self.client.get(f'/gp/admin/attempts?student={self.student.id}&gp=GP-0001').status_code, 200)

    def test_legacy_pending_disclosure_is_settled_on_launch(self):
        self.launch()
        attempt = self.attempt()
        state = dict(attempt.state)
        state['inputs'] = {k: {**v, 'status': 'resolved', 'outcome': 'independent'} for k, v in state['inputs'].items()}
        state['inputs']['total'] = {**state['inputs']['total'], 'status': 'revealed', 'outcome': 'incorrect'}
        state['pending'] = 'total'
        attempt.state = state
        db.session.commit()
        self.launch()
        self.assertEqual((self.attempt().state.get('pending'), self.attempt().state['question_done']), (None, True))


if __name__ == '__main__':
    unittest.main()
