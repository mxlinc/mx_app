"""Tests for moving selected unit items to another unit."""

import unittest
from pathlib import Path

from flask import Flask
from flask_login import LoginManager

from db import db
from lms.routes import lms_bp
from models import AUnit, UserTable


class UnitMoveItemsTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(
            __name__, template_folder=str(Path(__file__).resolve().parents[1] / 'templates')
        )
        self.app.config.update(
            TESTING=True,
            SECRET_KEY='unit-move-test-only',
            SQLALCHEMY_DATABASE_URI='sqlite://',
            SQLALCHEMY_ENGINE_OPTIONS={
                'execution_options': {'schema_translate_map': {AUnit.__table__.schema: None}}
            },
        )
        db.init_app(self.app)
        login_manager = LoginManager(self.app)
        login_manager.user_loader(lambda user_id: db.session.get(UserTable, int(user_id)))
        self.app.register_blueprint(lms_bp)
        self.context = self.app.app_context()
        self.context.push()
        db.metadata.create_all(db.engine, tables=[UserTable.__table__, AUnit.__table__])
        self.admin = UserTable(username='admin-move', user_role='admin')
        self.source = AUnit(au_name='Source', au_content='V-1|Q-2|I-3|Q-4')
        self.target = AUnit(au_name='Target', au_content='Q-9|I-3')
        db.session.add_all([self.admin, self.source, self.target])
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

    def move(self, payload, au_id=None):
        return self.client.post(f'/units/{au_id or self.source.au_id}/move-items', json=payload)

    def contents(self):
        db.session.expire_all()
        return (db.session.get(AUnit, self.source.au_id).au_content,
                db.session.get(AUnit, self.target.au_id).au_content)

    def test_moves_items_to_end_of_target_and_skips_duplicates(self):
        response = self.move({'target_au_id': self.target.au_id, 'codes': ['I-3', 'V-1']})
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(data['moved'], ['V-1'])
        self.assertEqual(data['skipped'], ['I-3'])
        self.assertEqual(self.contents(), ('Q-2|Q-4', 'Q-9|I-3|V-1'))

    def test_saves_unsaved_source_order_supplied_by_client(self):
        response = self.move({
            'target_au_id': self.target.au_id,
            'codes': ['Q-2'],
            'source_codes': ['Q-4', 'Q-2', 'V-1'],
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.contents(), ('Q-4|V-1', 'Q-9|I-3|Q-2'))

    def test_rejects_invalid_requests_without_changes(self):
        before = self.contents()
        cases = [
            ({'target_au_id': self.source.au_id, 'codes': ['V-1']}, 400),
            ({'target_au_id': 9999, 'codes': ['V-1']}, 404),
            ({'codes': ['V-1']}, 400),
            ({'target_au_id': self.target.au_id, 'codes': []}, 400),
            ({'target_au_id': self.target.au_id, 'codes': ['Q-404']}, 400),
        ]
        for payload, status in cases:
            with self.subTest(payload=payload):
                self.assertEqual(self.move(payload).status_code, status)
        self.assertEqual(self.contents(), before)

    def test_requires_admin(self):
        student = UserTable(username='student-move', user_role='student_new')
        db.session.add(student)
        db.session.commit()
        self.login(student)
        before = self.contents()
        response = self.move({'target_au_id': self.target.au_id, 'codes': ['V-1']})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.contents(), before)


if __name__ == '__main__':
    unittest.main()
