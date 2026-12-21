"""Replacing or removing a question image must change the URL and clean up the old file."""

import base64
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from flask import Flask
from flask_login import LoginManager

from db import db
from models import QBank, Quiz, UserTable
from qb import question_bp
from qb.db_utils import delete_unreferenced_image, save_question_to_db

PNG_DATA_URL = 'data:image/png;base64,' + base64.b64encode(b'\x89PNG new image').decode('ascii')
OLD_SRC = '/qimage/7.png'


class QuestionImageReplaceTests(unittest.TestCase):
    def setUp(self):
        self.images = tempfile.TemporaryDirectory()
        self.addCleanup(self.images.cleanup)
        patcher = patch('config.QIMAGE_PATH', self.images.name)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.old_file = Path(self.images.name) / '7.png'
        self.old_file.write_bytes(b'old image')

        self.app = Flask(__name__, template_folder=str(Path(__file__).resolve().parents[1] / 'templates'))
        self.app.config.update(
            TESTING=True,
            SECRET_KEY='question-image-replace-test-only',
            SQLALCHEMY_DATABASE_URI='sqlite://',
            SQLALCHEMY_ENGINE_OPTIONS={
                'execution_options': {'schema_translate_map': {QBank.__table__.schema: None}},
            },
        )
        db.init_app(self.app)
        login_manager = LoginManager(self.app)
        login_manager.user_loader(lambda user_id: db.session.get(UserTable, int(user_id)))
        self.app.register_blueprint(question_bp)
        self.context = self.app.app_context()
        self.context.push()
        db.metadata.create_all(db.engine, tables=[UserTable.__table__, QBank.__table__, Quiz.__table__])
        admin = UserTable(username='admin-test', user_role='admin')
        db.session.add(admin)
        db.session.add(QBank(id=7, type='mcq', topic='t', subtopic='s', level='1',
                             json={'id': 7, 'type': 'mcq', 'stem': {'latex': 'x'},
                                   'image': {'src': OLD_SRC, 'alt': ''}}))
        db.session.add(Quiz(id=1, title='Quiz A', question_ids='7',
                            questions_json=[{'id': 7, 'image': {'src': OLD_SRC, 'alt': ''}}]))
        db.session.commit()
        self.client = self.app.test_client()
        with self.client.session_transaction() as session:
            session['_user_id'] = str(admin.id)
            session['_fresh'] = True

    def tearDown(self):
        db.session.remove()
        db.engine.dispose()
        self.context.pop()

    def save(self, **data):
        final_json = {'type': 'mcq', 'stem': {'latex': 'x'}}
        saved, error = save_question_to_db('mcq', 't', 's', '1', final_json, {'id': 7, **data})
        self.assertIsNone(error)
        return saved

    def test_replacement_gets_new_url_and_old_file_is_removed(self):
        saved = self.save(image_data_url=PNG_DATA_URL)

        new_src = saved.json['image']['src']
        self.assertNotEqual(new_src, OLD_SRC)
        self.assertTrue((Path(self.images.name) / new_src[len('/qimage/'):]).exists())
        self.assertFalse(self.old_file.exists())
        self.assertEqual(db.session.get(Quiz, 1).questions_json[0]['image']['src'], new_src)

    def test_removed_image_is_dropped_from_quizzes_and_disk(self):
        saved = self.save(remove_image=True)

        self.assertNotIn('image', saved.json)
        self.assertFalse(self.old_file.exists())
        self.assertNotIn('image', db.session.get(Quiz, 1).questions_json[0])

    def test_old_file_is_kept_while_an_unrebuilt_quiz_still_uses_it(self):
        db.session.add(Quiz(id=2, title='ZZ archived', question_ids='7',
                            questions_json=[{'id': 7, 'image': {'src': OLD_SRC, 'alt': ''}}]))
        db.session.commit()

        self.save(image_data_url=PNG_DATA_URL)

        self.assertTrue(self.old_file.exists())

    def test_bulk_delete_removes_image_files_of_deleted_questions(self):
        db.session.delete(db.session.get(Quiz, 1))
        db.session.commit()

        response = self.client.post('/question/api/delete', json={'question_ids': [7]})

        self.assertTrue(response.get_json()['ok'])
        self.assertIsNone(db.session.get(QBank, 7))
        self.assertFalse(self.old_file.exists())

    def test_unchanged_image_is_left_alone(self):
        saved = self.save()

        self.assertEqual(saved.json['image']['src'], OLD_SRC)
        self.assertTrue(self.old_file.exists())

    def test_underscore_in_filename_is_matched_literally(self):
        replaced = Path(self.images.name) / 'a_b.png'
        replaced.write_bytes(b'replaced image')
        db.session.add(QBank(id=8, type='mcq', topic='t', subtopic='s', level='1',
                             json={'id': 8, 'image': {'src': '/qimage/axb.png', 'alt': ''}}))
        db.session.commit()

        delete_unreferenced_image('/qimage/a_b.png')

        self.assertFalse(replaced.exists())


if __name__ == '__main__':
    unittest.main()
