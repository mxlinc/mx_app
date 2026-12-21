import copy
import hashlib
import json
import unittest
import uuid
from pathlib import Path

from flask import Flask
from flask_login import LoginManager

from db import db
from gp.routes import gp_bp
from lms import lms_bp
from qb import qb_bp, question_bp
from models import (AUnit, GPAttempt, GPExercise, GPResponse, GPVersion, MyWorkList,
                    QuestionUploadToken, UserTable)

EXAMPLE = json.loads((Path(__file__).resolve().parents[1] / 'Client' / 'GP_EXAMPLE.json').read_text(encoding='utf-8'))
TOKEN = 'gp-test-token'


class GPTestBase(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__, template_folder=str(Path(__file__).resolve().parents[1] / 'templates'))
        self.app.config.update(
            TESTING=True, SECRET_KEY='gp-admin-test-only', SQLALCHEMY_DATABASE_URI='sqlite://',
            SQLALCHEMY_ENGINE_OPTIONS={'execution_options': {'schema_translate_map': {GPExercise.__table__.schema: None}}},
        )
        db.init_app(self.app)
        login_manager = LoginManager(self.app)
        login_manager.user_loader(lambda user_id: db.session.get(UserTable, int(user_id)))
        self.app.register_blueprint(gp_bp)
        self.app.register_blueprint(lms_bp)
        self.app.register_blueprint(qb_bp)
        self.app.register_blueprint(question_bp)
        self.context = self.app.app_context()
        self.context.push()
        db.metadata.create_all(db.engine, tables=[
            UserTable.__table__, QuestionUploadToken.__table__, AUnit.__table__, MyWorkList.__table__,
            GPExercise.__table__, GPVersion.__table__, GPAttempt.__table__, GPResponse.__table__,
        ])
        self.admin = UserTable(username='gp-admin', user_role='admin_new')
        self.legacy_admin = UserTable(username='old-admin', user_role='admin')
        self.unit = AUnit(au_name='Fractions', au_content='V-1|Q-2')
        db.session.add_all([self.admin, self.legacy_admin, self.unit])
        db.session.flush()
        db.session.add(QuestionUploadToken(user_id=self.admin.id, label='skill',
                                           token_hash=hashlib.sha256(TOKEN.encode()).hexdigest()))
        db.session.commit()
        self.client = self.app.test_client()
        self.login(self.admin)

    def tearDown(self):
        db.session.remove()
        db.engine.dispose()
        self.context.pop()

    def login(self, user):
        with self.client.session_transaction() as session:
            session['_user_id'] = str(user.id)
            session['_fresh'] = True

    def upload(self, doc=None):
        return self.client.post('/gp/api/upload', json={'document': doc or EXAMPLE})


class GPAdminTests(GPTestBase):
    def test_only_admin_new_can_use_gp_admin(self):
        self.login(self.legacy_admin)
        self.assertEqual(self.upload().status_code, 403)
        self.assertEqual(self.client.get('/gp/list').status_code, 403)

    def test_upload_creates_draft_and_rejects_invalid_documents(self):
        response = self.upload()
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json['gp_code'], 'GP-0001')
        loaded = self.client.get('/gp/api/GP-0001').json
        self.assertEqual((loaded['status'], loaded['document']), ('draft', EXAMPLE))

        broken = copy.deepcopy(EXAMPLE)
        broken['questions'][1]['inputs'][1]['answers'] = ['12']
        response = self.upload(broken)
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json['errors'][0]['question'], 'Q02')
        self.assertEqual(GPExercise.query.count(), 1)
        self.assertIn(b'GP-0001', self.client.get('/gp/list').data)

    def test_publish_creates_immutable_versions_and_drafts(self):
        self.upload()
        self.assertEqual(self.client.post('/gp/api/GP-0001/publish').json['version'], 1)
        self.assertEqual(self.client.post('/gp/api/GP-0001/publish').status_code, 409)

        edited = copy.deepcopy(EXAMPLE)
        edited['title'] = 'Edited title'
        saved = self.client.post('/gp/api/GP-0001/draft', json={'document': edited}).json
        self.assertEqual(saved['status'], 'published_with_draft')
        self.assertEqual(self.client.post('/gp/api/GP-0001/publish').json['version'], 2)

        versions = GPVersion.query.order_by(GPVersion.version).all()
        self.assertEqual([v.document['title'] for v in versions], [EXAMPLE['title'], 'Edited title'])

        self.client.post('/gp/api/GP-0001/draft', json={'document': EXAMPLE})
        self.assertEqual(self.client.post('/gp/api/GP-0001/discard-draft').json['status'], 'published')
        self.assertEqual(self.client.get('/gp/api/GP-0001').json['document']['title'], 'Edited title')

    def test_delete_only_before_publishing(self):
        self.upload()
        self.upload()
        self.client.post('/gp/api/GP-0001/publish')
        self.assertEqual(self.client.post('/gp/api/GP-0001/delete').status_code, 409)
        self.assertTrue(self.client.post('/gp/api/GP-0002/delete').json['ok'])
        self.assertEqual([e.code for e in GPExercise.query.all()], ['GP-0001'])

    def test_add_to_unit_appends_published_gp_once(self):
        self.upload()
        self.assertEqual(self.client.post('/gp/api/GP-0001/add-to-unit', json={'au_id': self.unit.au_id}).status_code, 409)
        self.client.post('/gp/api/GP-0001/publish')
        first = self.client.post('/gp/api/GP-0001/add-to-unit', json={'au_id': self.unit.au_id}).json
        second = self.client.post('/gp/api/GP-0001/add-to-unit', json={'au_id': self.unit.au_id}).json
        self.assertEqual((first['added'], first['au_content']), (True, 'V-1|Q-2|GP-0001'))
        self.assertFalse(second['added'])

    def test_validate_previews_valid_cards_when_another_card_is_broken(self):
        doc = copy.deepcopy(EXAMPLE)
        doc['questions'][0]['inputs'][0]['answers'] = ['x']
        data = self.client.post('/gp/api/validate', json={'document': doc}).json
        self.assertFalse(data['ok'])
        self.assertEqual(sorted(data['previews']), ['1', '2', '3'])
        self.assertIn('gp-Q03-arrow', data['previews']['2']['svg'])

    def test_preview_grading_follows_retry_rules_and_stores_nothing(self):
        triangle = EXAMPLE['questions'][0]['inputs'][0]
        grade = lambda raw, attempt: self.client.post(  # noqa: E731
            '/gp/api/preview/grade', json={'input': triangle, 'raw': raw, 'try': attempt}).json
        self.assertEqual(grade('', 1)['status'], 'invalid')
        self.assertEqual(grade('72', 1)['hint'], {'code': 'HALF', 'message': triangle['hints'][0]['message']})
        self.assertEqual(grade('36', 2)['outcome'], 'assisted')
        revealed = grade('30', 2)
        self.assertEqual((revealed['status'], revealed['answer']), ('revealed', 36))
        self.assertEqual((GPAttempt.query.count(), GPResponse.query.count()), (0, 0))


class GPUploadApiTests(GPTestBase):
    def api(self, doc, submission_id, token=TOKEN):
        headers = {'Authorization': f'Bearer {token}'} if token else {}
        return self.client.post('/api/gp-uploads', json={'submission_id': submission_id, 'document': doc}, headers=headers)

    def test_upload_api_is_idempotent_and_reports_errors(self):
        submission = str(uuid.uuid4())
        self.assertEqual(self.api(EXAMPLE, submission, token=None).status_code, 401)
        created = self.api(EXAMPLE, submission)
        self.assertEqual((created.status_code, created.json['gp_code'], created.json['status']), (201, 'GP-0001', 'draft'))
        replay = self.api(EXAMPLE, submission)
        self.assertEqual((replay.status_code, replay.json['gp_code']), (200, 'GP-0001'))
        changed = copy.deepcopy(EXAMPLE)
        changed['title'] = 'Different'
        self.assertEqual(self.api(changed, submission).status_code, 409)

        broken = copy.deepcopy(EXAMPLE)
        del broken['questions'][0]['inputs'][0]['solution']
        invalid = self.api(broken, str(uuid.uuid4()))
        self.assertEqual(invalid.status_code, 422)
        self.assertEqual(invalid.json['errors'][0]['path'], 'questions[0].inputs[0]')
        self.assertEqual(GPExercise.query.count(), 1)

    def test_upload_api_requires_admin_new_token(self):
        self.admin.user_role = 'admin'
        db.session.commit()
        self.assertEqual(self.api(EXAMPLE, str(uuid.uuid4())).status_code, 403)


if __name__ == '__main__':
    unittest.main()
