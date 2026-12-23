"""Tests for approved unused-question quiz sets."""

import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

from flask import Flask

from db import db
from models import QBank, Quiz

TOOL_PATH = Path(__file__).resolve().parents[1] / '.github' / 'skills' / 'mx-quiz-sets' / 'quiz_sets.py'
spec = importlib.util.spec_from_file_location('quiz_sets', TOOL_PATH)
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


class QuizSetsTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.config.update(
            SQLALCHEMY_DATABASE_URI='sqlite://',
            SQLALCHEMY_ENGINE_OPTIONS={
                'execution_options': {'schema_translate_map': {QBank.__table__.schema: None}},
            },
        )
        db.init_app(self.app)
        self.context = self.app.app_context()
        self.context.push()
        db.metadata.create_all(db.engine, tables=[QBank.__table__, Quiz.__table__])
        with db.session.begin():
            db.session.add_all(QBank(id=i, type='unknown', json={}, topic='Keep') for i in range(1, 31))
            db.session.add(Quiz(title='ZZ archived', question_ids=' 1, 2 '))

    def tearDown(self):
        db.session.remove()
        db.engine.dispose()
        self.context.pop()

    def test_split_distributes_remainder_across_last_two(self):
        for count, expected in (
            (0, []), (5, [5]), (9, None), (10, [5, 5]),
            (29, [5, 5, 5, 7, 7]), (30, [5] * 6),
            (31, [5, 5, 5, 5, 5, 6]), (32, [5, 5, 5, 5, 6, 6]),
            (33, [5, 5, 5, 5, 6, 7]), (34, [5, 5, 5, 5, 7, 7]),
        ):
            with self.subTest(count=count):
                self.assertEqual(tool.split_sizes(count), expected)

    def test_preview_counts_archived_references_as_used(self):
        self.assertEqual(tool.unused_ids(), list(range(3, 31)))
        self.assertEqual(Quiz.query.count(), 1)

    def test_create_verifies_drafts_and_preserves_metadata(self):
        ids = list(range(3, 31))
        result = tool.create_sets('Shared Title', ids, tool.split_sizes(len(ids)))
        self.assertTrue(result['verified'])
        self.assertEqual([q['size'] for q in result['quizzes']], [5, 5, 5, 6, 7])
        self.assertEqual(result['remaining_unused'], 0)
        self.assertTrue(all(q.topic == 'Keep' for q in QBank.query.all()))
        created = Quiz.query.filter(Quiz.title == 'Shared Title').all()
        self.assertEqual(len(created), 5)
        self.assertTrue(all(q.status == 'draft' and q.description == '' and q.topic == ''
                            and q.subtopic == '' and q.level == '' for q in created))
        db.session.remove()
        with self.assertRaisesRegex(ValueError, 'inventory changed'):
            tool.create_sets('Shared Title', ids, tool.split_sizes(len(ids)))

    def test_stale_preview_and_invalid_split_do_not_create(self):
        for ids, sizes in ((list(range(1, 31)), [5] * 6),
                           (list(range(3, 31)), [5] * 5)):
            with self.subTest(ids=ids):
                with self.assertRaises(ValueError):
                    tool.create_sets('Title', ids, sizes)
                self.assertEqual(Quiz.query.count(), 1)
                db.session.remove()

    def test_builder_failure_rolls_back_all_sets(self):
        from qb.quizzes import build_questions_json

        calls = 0

        def fail_second(ids):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise ValueError('Rendering failed')
            return build_questions_json(ids)

        with patch('qb.quizzes.build_questions_json', side_effect=fail_second):
            with self.assertRaisesRegex(ValueError, 'Rendering failed'):
                tool.create_sets('Title', list(range(3, 31)), [5, 5, 5, 6, 7])
        self.assertEqual(Quiz.query.count(), 1)


if __name__ == '__main__':
    unittest.main()
