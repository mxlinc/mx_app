"""Tests for creating users from the admin dashboard."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from flask import Flask, g
from flask_login import LoginManager
from sqlalchemy.exc import SQLAlchemyError

from db import db
from lms import lms_bp
from lms.dashboard import TILES, dashboard_sections, read_layout
from models import UserTable


class AdminCreateUserTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__, template_folder=str(Path(__file__).resolve().parents[1] / 'templates'))
        self.app.config.update(
            TESTING=True, SECRET_KEY='create-user-test', SQLALCHEMY_DATABASE_URI='sqlite://',
            SQLALCHEMY_ENGINE_OPTIONS={'execution_options': {'schema_translate_map': {UserTable.__table__.schema: None}}},
        )
        db.init_app(self.app)
        login_manager = LoginManager(self.app)
        login_manager.user_loader(lambda user_id: db.session.get(UserTable, int(user_id)))
        self.app.register_blueprint(lms_bp)
        for endpoint in (
            'question.list_questions_page', 'question.bulk_edit_page', 'question.upload_page',
            'qb.quiz_list_page', 'qb.assign_page', 'upload_jobs.jobs', 'upload_jobs.tokens',
            'gp.gp_list_page',
        ):
            self.app.add_url_rule(f'/test/{endpoint}', endpoint, lambda: '')
        self.context = self.app.app_context()
        self.context.push()
        db.metadata.create_all(db.engine, tables=[UserTable.__table__])
        self.admin = UserTable(username='admin', user_role='admin_new')
        db.session.add(self.admin)
        db.session.commit()
        self.client = self.app.test_client()
        self.login(self.admin)
        response = self.client.get('/admin-new')
        self.assertEqual(response.status_code, 200)
        self.assertIn(b'Add a New User', response.data)
        with self.client.session_transaction() as browser_session:
            self.csrf = browser_session['create_user_csrf']

    def tearDown(self):
        db.session.remove()
        db.engine.dispose()
        self.context.pop()

    def login(self, user):
        with self.client.session_transaction() as browser_session:
            browser_session['_user_id'] = str(user.id)
            browser_session['_fresh'] = True

    def payload(self, **changes):
        data = {
            'username': ' ExampleUser ', 'password_hash': '001234', 'user_role': 'student_new',
            'full_name': 'Example User', 'student_level': '5', 'hint': 'Example hint',
            'csrf_token': self.csrf,
        }
        data.update(changes)
        return data

    def test_creates_active_user_and_preserves_password(self):
        response = self.client.post('/admin-new/users', json=self.payload())
        self.assertEqual(response.status_code, 201)
        user = UserTable.query.filter_by(username='exampleuser').one()
        self.assertEqual((user.is_active, user.password_hash, user.user_role), (True, '001234', 'student_new'))
        self.assertEqual((user.full_name, user.student_level, user.hint), ('Example User', '5', 'Example hint'))
        with self.client.session_transaction() as browser_session:
            browser_session.clear()
        response = self.client.post('/login', data={'username': 'ExampleUser', 'password': '001234'})
        self.assertTrue(response.location.endswith('/student-new'))

    def test_role_is_editable_and_optional_details_can_be_empty(self):
        response = self.client.post('/admin-new/users', json=self.payload(
            user_role='teacher', student_level='', hint='',
        ))
        self.assertEqual(response.status_code, 201)
        self.assertEqual(UserTable.query.filter_by(username='exampleuser').one().user_role, 'teacher')

    def test_duplicate_invalid_input_and_csrf(self):
        self.assertEqual(self.client.post('/admin-new/users', json=self.payload()).status_code, 201)
        self.assertEqual(self.client.post('/admin-new/users', json=self.payload(username='EXAMPLEUSER')).status_code, 409)
        for changes in ({'username': '  '}, {'password_hash': ''}, {'user_role': []},
                        {'full_name': None}, {'student_level': 5}):
            with self.subTest(changes=changes):
                self.assertEqual(self.client.post('/admin-new/users', json=self.payload(**changes)).status_code, 400)
        for token in ('wrong', '', 'é', None):
            with self.subTest(token=token):
                self.assertEqual(self.client.post('/admin-new/users', json=self.payload(csrf_token=token)).status_code, 403)
        self.assertEqual(self.client.post('/admin-new/users', json=[]).status_code, 400)
        self.assertEqual(UserTable.query.count(), 2)

    def test_only_admin_new_can_create_users(self):
        for role in ('student_new', 'teacher', 'admin'):
            with self.subTest(role=role):
                self.admin.user_role = role
                db.session.commit()
                self.assertEqual(self.client.post('/admin-new/users', json=self.payload()).status_code, 403)
        with self.client.session_transaction() as browser_session:
            browser_session.clear()
        g.pop('_login_user', None)
        self.assertEqual(self.client.post('/admin-new/users', json=self.payload()).status_code, 401)
        self.assertEqual(UserTable.query.count(), 1)

    def test_dashboard_layout_is_saved_to_file_and_applied(self):
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / 'layout.json')
            self.app.config['DASHBOARD_LAYOUT_PATH'] = path
            payload = {
                'csrf_token': self.csrf,
                'content': [{'id': 'guided-practice', 'label': 'Guided Practice (GP)'},
                            {'id': 'quizzes', 'label': ''}],
                'actions': [{'id': 'latest-report', 'label': ' <b>Progress</b> '}],
            }
            self.assertEqual(self.client.post('/admin-new/layout', json=payload).status_code, 200)
            self.assertEqual(read_layout(path)['labels'], {'latest-report': '<b>Progress</b>'})
            sections = dashboard_sections(path, True)
            content, actions = ([tile['id'] for tile in section['tiles']] for section in sections)
            # Tiles left out of the file (like ones added later) are still shown.
            self.assertEqual(len(content), len(TILES['content']))
            self.assertLess(content.index('guided-practice'), content.index('quizzes'))
            self.assertEqual(len(actions), len(TILES['actions']))
            page = self.client.get('/admin-new').data
            self.assertIn(b'&lt;b&gt;Progress&lt;/b&gt;', page)
            self.assertNotIn(b'<b>Progress', page)

            for changes, status in (({'csrf_token': 'wrong'}, 403),
                                    ({'content': [{'id': 'nope', 'label': ''}]}, 400),
                                    ({'actions': [{'id': 'add-user', 'label': 'x' * 61}]}, 400)):
                with self.subTest(changes=changes):
                    response = self.client.post('/admin-new/layout', json={**payload, **changes})
                    self.assertEqual(response.status_code, status)
            self.admin.user_role = 'admin'
            db.session.commit()
            self.assertEqual(self.client.post('/admin-new/layout', json=payload).status_code, 403)

    def test_database_failure_is_reported(self):
        with self.assertLogs('lms.routes', level='ERROR'):
            with patch.object(db.session, 'commit', side_effect=SQLAlchemyError('test failure')):
                response = self.client.post('/admin-new/users', json=self.payload())
        self.assertEqual(response.status_code, 500)
        self.assertFalse(response.json['ok'])
        self.assertEqual(UserTable.query.count(), 1)


if __name__ == '__main__':
    unittest.main()
