"""MHS validation, authoring, and quiz integration."""

import copy
import base64
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from flask import Flask, g
from flask_login import LoginManager
from PIL import Image

from db import db
from models import MyWorkList, QBank, Quiz, QuizExecution, UserStreak, UserTable
from qb.handlers.mhs import MHSError, MHSHandler, validate_mhs
from qb import qb_bp, question_bp
from qb.questions import _parse_mixed_upload, generate_review_set_html


QUESTION = {
    'type': 'mhs',
    'stem': {'latex': 'Select the triangles.'},
    'image': {'src': '/qimage/test.png', 'alt': 'Three shapes'},
    'mode': 'all',
    'visibility': 'visible',
    'hotspots': [
        {'id': 'hotspot1', 'x': 0.1, 'y': 0.1, 'width': 0.2, 'height': 0.3},
        {'id': 'hotspot2', 'x': 0.4, 'y': 0.1, 'width': 0.2, 'height': 0.3},
        {'id': 'hotspot3', 'x': 0.7, 'y': 0.1, 'width': 0.2, 'height': 0.3},
    ],
    'answer': {'correct_hotspot_ids': ['hotspot1', 'hotspot3']},
}


class MHSTests(unittest.TestCase):
    def setUp(self):
        self.question = copy.deepcopy(QUESTION)

    def test_out_of_bounds_touching_and_overlapping_regions_are_invalid(self):
        for rect in (
            {'x': 0.9, 'y': 0.1, 'width': 0.2, 'height': 0.3},
            {'x': 0.3, 'y': 0.1, 'width': 0.1, 'height': 0.3},
            {'x': 0.2, 'y': 0.2, 'width': 0.1, 'height': 0.1},
            {'x': 0.1, 'y': 0.1, 'width': 0, 'height': 0.1},
        ):
            with self.subTest(rect=rect):
                candidate = copy.deepcopy(self.question)
                candidate['hotspots'][1].update(rect)
                with self.assertRaises(MHSError):
                    validate_mhs(candidate)

    def test_bad_correct_hotspots_are_rejected(self):
        for correct in ([], ['hotspot1', 'hotspot1'], ['hotspot4']):
            self.question['answer']['correct_hotspot_ids'] = correct
            with self.assertRaises(MHSError):
                validate_mhs(self.question)

    def test_hotspot_coordinates_must_be_json_numbers(self):
        self.question['hotspots'][0]['x'] = '0.1'
        with self.assertRaises(MHSError):
            validate_mhs(self.question)

    def test_duplicate_type_does_not_change_mhs_into_another_type(self):
        block = _parse_mixed_upload('question=Test\ntype=MHS\ntype=MCQ\nopt1=A')[0]
        self.assertEqual(block['type'], 'MHS')
        self.assertIn('Duplicate type field.', block['mhs_errors'])

    def test_review_set_shows_saved_selection_and_correct_region(self):
        item = {'sequence': 1, 'question': self.question, 'qtype': 'mhs',
                'correct_answer': 'hotspot1, hotspot3', 'user_answer': '[{"x":0.2,"y":0.2}]'}
        html = generate_review_set_html(student_name='Student', n=1, quizzes=[{
            'quiz_code': 'Q-0001', 'quiz_title': 'Test', 'score': '0 of 1',
            'completed_at': None, 'total': 1, 'questions': [item],
        }])
        self.assertIn('<circle cx="200.0" cy="200.0"', html)
        self.assertEqual(html.count('<rect '), 2)


class MHSSaveTests(unittest.TestCase):
    def setUp(self):
        self.images = tempfile.TemporaryDirectory()
        self.addCleanup(self.images.cleanup)
        self.path_patch = patch('config.QIMAGE_PATH', self.images.name)
        self.path_patch.start()
        self.addCleanup(self.path_patch.stop)
        self.cleanup_patch = patch('qb.question_upload.QIMAGE_PATH', self.images.name)
        self.cleanup_patch.start()
        self.addCleanup(self.cleanup_patch.stop)
        self.app = Flask(__name__)
        self.app.config.update(
            TESTING=True, LATEX_RENDERER='mathml', SQLALCHEMY_DATABASE_URI='sqlite://',
            SQLALCHEMY_ENGINE_OPTIONS={'execution_options': {
                'schema_translate_map': {QBank.__table__.schema: None},
            }},
        )
        db.init_app(self.app)
        self.context = self.app.app_context()
        self.context.push()
        db.metadata.create_all(db.engine, tables=[QBank.__table__])
        image = io.BytesIO()
        Image.new('RGB', (4, 4), 'white').save(image, format='PNG')
        self.image = 'data:image/png;base64,' + base64.b64encode(image.getvalue()).decode('ascii')

    def tearDown(self):
        db.session.remove()
        db.engine.dispose()
        self.context.pop()

    def test_invalid_edit_does_not_change_question(self):
        question = copy.deepcopy(QUESTION)
        question['image'].pop('src')
        saved, error = MHSHandler.save_question({'question': question, 'image_data_url': self.image})
        self.assertIsNone(error)
        original = copy.deepcopy(saved.json)
        question['hotspots'][0]['width'] = 1
        edited, error = MHSHandler.save_question({'id': saved.id, 'question': question})
        self.assertIsNone(edited)
        self.assertIsNotNone(error)
        self.assertEqual(db.session.get(QBank, saved.id).json, original)

    def test_cannot_retype_existing_ohs(self):
        db.session.add(QBank(id=9, type='ohs', json={'type': 'ohs'}))
        db.session.commit()
        saved, error = MHSHandler.save_question({'id': 9, 'question': copy.deepcopy(QUESTION)})
        self.assertIsNone(saved)
        self.assertIn('existing MHS', error)
        self.assertEqual(db.session.get(QBank, 9).type, 'ohs')


class MHSAttemptTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__, template_folder=str(Path(__file__).resolve().parents[1] / 'templates'))
        self.app.config.update(
            TESTING=True, LATEX_RENDERER='mathml', SECRET_KEY='test-mhs-only', SQLALCHEMY_DATABASE_URI='sqlite://',
            SQLALCHEMY_ENGINE_OPTIONS={'execution_options': {
                'schema_translate_map': {QBank.__table__.schema: None},
            }},
        )
        db.init_app(self.app)
        login = LoginManager(self.app)
        login.user_loader(lambda user_id: db.session.get(UserTable, int(user_id)))
        self.app.register_blueprint(qb_bp)
        self.app.register_blueprint(question_bp)
        self.context = self.app.app_context()
        self.context.push()
        db.metadata.create_all(db.engine, tables=[
            UserTable.__table__, QBank.__table__, Quiz.__table__, QuizExecution.__table__,
            MyWorkList.__table__, UserStreak.__table__,
        ])
        self.user = UserTable(username='student', user_role='student_new')
        question = {**copy.deepcopy(QUESTION), 'id': 9}
        self.quiz = Quiz(id=1, title='Test', quiz_code='Q-0001', question_ids='9', questions_json=[question])
        db.session.add_all([self.user, self.quiz, QBank(id=9, type='mhs', json=question)])
        db.session.flush()
        self.work = MyWorkList(user='student', user_id=self.user.id, au_name='Unit',
                               item_code='Q-0001', status='assigned')
        db.session.add(self.work)
        db.session.commit()
        self.client = self.app.test_client()
        with self.client.session_transaction() as session:
            session['_user_id'] = str(self.user.id)
            session['_fresh'] = True

    def tearDown(self):
        db.session.remove()
        db.engine.dispose()
        self.context.pop()

    def test_student_execution_uses_existing_answer_and_completion_routes(self):
        response = self.client.get('/quiz/execute?user=1&quiz=1')
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'correct_hotspot_ids', response.data)
        payload = {'user_id': 1, 'quiz_id': 1, 'question_id': 9, 'question_sequence': 0,
                   'user_answer': '[{"x":0.2,"y":0.2}]',
                   'correct_answer': 'hotspot1, hotspot3', 'is_correct': False}
        self.assertTrue(self.client.post('/quiz/api/submit-answer', json=payload).json['ok'])
        self.assertTrue(self.client.post('/quiz/api/submit-answer', json=payload).json['ok'])
        self.assertEqual(QuizExecution.query.count(), 1)
        self.assertEqual(db.session.get(MyWorkList, self.work.id).questions_answered, 1)
        finished = self.client.post('/quiz/api/complete-quiz', json={'user_id': 1, 'quiz_id': 1})
        self.assertEqual(finished.status_code, 200)
        self.assertEqual(finished.json['total'], 1)
        self.assertEqual(db.session.get(MyWorkList, self.work.id).status, 'done')

    def test_mhs_question_can_be_loaded_for_display_and_edit(self):
        response = self.client.get('/question/api/display/9')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json['question']['hotspots'], QUESTION['hotspots'])

    def test_mhs_edit_syncs_to_active_quizzes_but_not_zz_quizzes(self):
        archived = Quiz(id=2, title='ZZ archived', quiz_code='Q-0002', question_ids='9',
                        questions_json=copy.deepcopy(self.quiz.questions_json))
        admin = UserTable(username='admin', user_role='admin_new')
        db.session.add_all([archived, admin])
        db.session.commit()
        with self.client.session_transaction() as session:
            session['_user_id'] = str(admin.id)
            session['_fresh'] = True
        g.pop('_login_user', None)
        edited = copy.deepcopy(QUESTION)
        edited['stem']['latex'] = 'Edited question'
        edited['stem']['feedback'] = {'latex': 'Updated feedback'}
        saved = self.client.post('/question/api/save', json={'id': 9, 'type': 'mhs', 'question': edited})
        self.assertTrue(saved.json['ok'], saved.json)
        self.assertTrue(db.session.get(QBank, 9).sync_required)
        self.assertEqual(db.session.get(Quiz, 1).questions_json[0]['stem']['latex'], 'Select the triangles.')
        result = self.client.post('/quiz/api/resync-quizzes')
        self.assertTrue(result.json['ok'], result.json)
        self.assertEqual(db.session.get(Quiz, 1).questions_json[0]['stem']['latex'], 'Edited question')
        self.assertEqual(db.session.get(Quiz, 1).questions_json[0]['stem']['feedback']['latex'], 'Updated feedback')
        self.assertEqual(db.session.get(Quiz, 2).questions_json[0]['stem']['latex'], 'Select the triangles.')


if __name__ == '__main__':
    unittest.main()
