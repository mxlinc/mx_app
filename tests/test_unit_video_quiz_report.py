"""Isolated tests for the unit video and quiz count report."""

import csv
import io
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from flask import Flask, g
from flask_login import LoginManager
from sqlalchemy import URL
from sqlalchemy.exc import SQLAlchemyError

from db import db
from lms.routes import lms_bp
from models import AUnit, UserTable, Video
from unit_video_quiz_report import report_rows, write_report


class UnitVideoQuizReportTests(unittest.TestCase):
    def setUp(self):
        app = Flask(__name__)
        app.config.update(
            SQLALCHEMY_DATABASE_URI='sqlite://',
            SQLALCHEMY_ENGINE_OPTIONS={
                'execution_options': {'schema_translate_map': {AUnit.__table__.schema: None}},
            },
        )
        db.init_app(app)
        self.context = app.app_context()
        self.context.push()
        db.metadata.create_all(db.engine, tables=[AUnit.__table__, Video.__table__])

    def tearDown(self):
        db.session.remove()
        db.engine.dispose()
        self.context.pop()

    def test_counts_quizzes_in_unit_order_and_keeps_empty_units(self):
        db.session.add_all([
            Video(lesson_code='V-1', file_name='one', display_name='First, video'),
            Video(lesson_code='V-2', file_name='two', display_name='Second'),
            AUnit(
                au_area='Math', au_name='Sequences',
                au_content='Q-before | V-1 | Q-1 | I-1 | Q-2 | V-2 | V-missing | Q-3',
            ),
            AUnit(au_area='Math', au_name='Empty', au_content='Q-1|I-1'),
        ])
        db.session.commit()

        rows = report_rows()
        self.assertEqual(rows, [
            ['Math', 'Empty', '', '', ''],
            ['Math', 'Sequences', 'V-1', 'First, video', 2],
            ['Math', 'Sequences', 'V-2', 'Second', 0],
            ['Math', 'Sequences', 'V-missing', 'Video unavailable', 1],
        ])
        output = io.StringIO(newline='')
        write_report(output, rows)
        self.assertEqual(list(csv.reader(io.StringIO(output.getvalue()))), [
            ['Unit Area', 'Unit Name', 'Video Code', 'Video Name', 'Quiz Count'],
            ['Math', 'Empty', '', '', ''],
            ['Math', 'Sequences', 'V-1', 'First, video', '2'],
            ['Math', 'Sequences', 'V-2', 'Second', '0'],
            ['Math', 'Sequences', 'V-missing', 'Video unavailable', '1'],
        ])

    def test_missing_area_and_repeated_codes(self):
        db.session.add(AUnit(
            au_name='Repeated', au_content='V-1|Q-1|Q-1|V-1|Q-2',
        ))
        db.session.commit()
        self.assertEqual(report_rows(), [
            ['Uncategorised', 'Repeated', 'V-1', 'Video unavailable', 2],
            ['Uncategorised', 'Repeated', 'V-1', 'Video unavailable', 1],
        ])

    def test_command_writes_csv_from_configured_database(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / 'report.db'
            output = Path(directory) / 'report.csv'
            with closing(sqlite3.connect(database)) as connection, connection:
                connection.executescript("""
                    CREATE TABLE a_unit (
                        au_id INTEGER PRIMARY KEY, au_area TEXT, au_name TEXT,
                        au_topic TEXT, au_level TEXT, au_content TEXT, last_updated TEXT
                    );
                    CREATE TABLE videos (
                        id INTEGER PRIMARY KEY, lesson_code TEXT, display_name TEXT
                    );
                    INSERT INTO a_unit (au_area, au_name, au_content)
                        VALUES ('Math', 'Unit', 'V-1|Q-1|Q-2');
                    INSERT INTO videos (lesson_code, display_name)
                        VALUES ('V-1', 'Video');
                """)
            env = os.environ.copy()
            env['DATABASE_URL'] = URL.create('sqlite', database=str(database)).render_as_string()
            env['APP_SCHEMA'] = 'main'
            script = Path(__file__).resolve().parents[1] / 'unit_video_quiz_report.py'
            subprocess.run(
                [sys.executable, str(script), '--output', str(output)],
                env=env, check=True, capture_output=True, text=True,
            )
            with output.open(encoding='utf-8-sig', newline='') as csv_file:
                self.assertEqual(list(csv.reader(csv_file)), [
                    ['Unit Area', 'Unit Name', 'Video Code', 'Video Name', 'Quiz Count'],
                    ['Math', 'Unit', 'V-1', 'Video', '2'],
                ])


class UnitVideoQuizReportPageTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(
            __name__, template_folder=str(Path(__file__).resolve().parents[1] / 'templates'),
        )
        self.app.config.update(
            TESTING=True, SECRET_KEY='report-test-only', SQLALCHEMY_DATABASE_URI='sqlite://',
            SQLALCHEMY_ENGINE_OPTIONS={
                'execution_options': {'schema_translate_map': {AUnit.__table__.schema: None}},
            },
        )
        db.init_app(self.app)
        login = LoginManager(self.app)
        login.login_view = 'lms.login'
        login.user_loader(lambda user_id: db.session.get(UserTable, int(user_id)))
        self.app.register_blueprint(lms_bp)
        for endpoint in (
            'question.list_questions_page', 'question.bulk_edit_page', 'question.upload_page',
            'qb.quiz_list_page', 'qb.assign_page', 'upload_jobs.jobs', 'upload_jobs.tokens',
            'gp.gp_list_page',
        ):
            self.app.add_url_rule(f'/test/{endpoint}', endpoint, lambda: '')
        self.context = self.app.app_context()
        self.context.push()
        db.metadata.create_all(
            db.engine, tables=[UserTable.__table__, AUnit.__table__, Video.__table__],
        )
        self.admin = UserTable(username='admin', user_role='admin_new')
        db.session.add_all([
            self.admin,
            AUnit(
                au_area='Math', au_name='Visible',
                au_content='V-zero|V-ten|' + '|'.join(['Q-1'] * 10)
                + '|V-eleven|' + '|'.join(['Q-1'] * 11),
            ),
            AUnit(au_area=' zZ ', au_name='Excluded unit', au_content='V-excluded'),
            AUnit(au_area='Math', au_name='Empty', au_content='Q-before'),
        ])
        db.session.commit()
        self.client = self.app.test_client()
        with self.client.session_transaction() as session:
            session['_user_id'] = str(self.admin.id)
            session['_fresh'] = True

    def tearDown(self):
        db.session.remove()
        db.engine.dispose()
        self.context.pop()

    def test_dashboard_tile_and_default_highlights(self):
        dashboard = self.client.get('/admin-new').get_data(as_text=True)
        self.assertIn('href="/unit-video-quiz-report"', dashboard)
        self.assertIn('Unit Video Quiz Report', dashboard)
        response = self.client.get('/unit-video-quiz-report')
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn('value="10"', html)
        self.assertIn('Visible', html)
        self.assertNotIn('Excluded unit', html)
        self.assertIn('<td class="quiz-zero">0</td>', html)
        self.assertIn('<td>10</td>', html)
        self.assertIn('<td class="quiz-high">11</td>', html)
        self.assertIn('<td></td>', html)
        self.assertIn('no-store', response.headers['Cache-Control'])

    def test_threshold_boundaries_and_invalid_inputs(self):
        html = self.client.get('/unit-video-quiz-report?threshold=0').get_data(as_text=True)
        self.assertIn('<td class="quiz-zero">0</td>', html)
        self.assertIn('<td class="quiz-high">10</td>', html)
        html = self.client.get('/unit-video-quiz-report?threshold=11').get_data(as_text=True)
        self.assertIn('<td>11</td>', html)
        self.assertNotIn('class="quiz-high"', html)
        for value in ('', '-1', '1.5', 'abc', '9' * 101):
            with self.subTest(value=value):
                response = self.client.get('/unit-video-quiz-report', query_string={'threshold': value})
                self.assertEqual(response.status_code, 400)
                self.assertIn('Enter a non-negative whole number', response.get_data(as_text=True))
                self.assertNotIn('Unit videos and following quiz counts', response.get_data(as_text=True))

    def test_admin_only_and_database_failure(self):
        for role in ('admin', 'admin_new'):
            self.admin.user_role = role
            db.session.commit()
            self.assertEqual(self.client.get('/unit-video-quiz-report').status_code, 200)
        for role in ('student', 'teacher'):
            self.admin.user_role = role
            db.session.commit()
            self.assertEqual(self.client.get('/unit-video-quiz-report').status_code, 403)
        g.pop('_login_user', None)
        self.assertEqual(self.app.test_client().get('/unit-video-quiz-report').status_code, 302)
        g.pop('_login_user', None)
        self.admin.user_role = 'admin'
        db.session.commit()
        with patch('lms.reports.unit_video_quiz_rows', side_effect=SQLAlchemyError('test')):
            response = self.client.get('/unit-video-quiz-report')
        self.assertEqual(response.status_code, 503)
        self.assertIn('Unable to load the report', response.get_data(as_text=True))


if __name__ == '__main__':
    unittest.main()
