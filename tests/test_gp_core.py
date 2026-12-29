import copy
import json
import unittest
from fractions import Fraction
from pathlib import Path

from flask import Flask
from sqlalchemy.exc import IntegrityError

from db import db
from gp.grading import InvalidSubmission, grade
from gp.svg import sanitize_svg
from gp.validation import validate_document
from models import GPAttempt, GPExercise, GPVersion, MyWorkList, UserTable

EXAMPLE = json.loads((Path(__file__).resolve().parents[1] / 'Client' / 'GP_EXAMPLE.json').read_text(encoding='utf-8'))
SVG_OPEN = "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'>"


def find_input(doc, input_id):
    for question in doc['questions']:
        for item in question['inputs']:
            if item['id'] == input_id:
                return item
    raise KeyError(input_id)


class SvgSanitizerTests(unittest.TestCase):
    def assert_rejected(self, body, fragment):
        result = sanitize_svg(SVG_OPEN + body + '</svg>', 'gp-Q01')
        self.assertEqual(result.svg, '')
        self.assertTrue(any(fragment in e for e in result.errors), result.errors)

    def test_unsafe_content_is_rejected(self):
        self.assert_rejected('<script>alert(1)</script>', '<script>')
        self.assert_rejected("<rect width='1' height='1' onclick='x()'/>", 'onclick')
        self.assert_rejected('<foreignObject/>', '<foreignObject>')
        self.assert_rejected("<use href='https://evil.example/a.svg#x'/>", 'local id')
        self.assert_rejected("<rect width='1' height='1' fill='url(https://evil.example/x)'/>", 'local url')
        self.assert_rejected("<rect width='1' height='1' fill='url(data:x)'/>", 'unsafe value')
        self.assert_rejected("<rect width='1' height='1' style='position:fixed'/>", 'style')
        self.assert_rejected("<rect width='1' height='1' data-x='1'/>", 'data-x')
        self.assert_rejected("<use href='#missing'/>", 'unknown id')

    def test_doctype_and_missing_view_box_are_rejected(self):
        doctype = sanitize_svg("<!DOCTYPE svg [<!ENTITY a 'x'>]><svg viewBox='0 0 1 1'/>", 's')
        self.assertTrue(doctype.errors)
        no_view_box = sanitize_svg("<svg xmlns='http://www.w3.org/2000/svg'/>", 's')
        self.assertTrue(any('viewBox' in e for e in no_view_box.errors))

    def test_ids_and_local_references_are_scoped(self):
        result = sanitize_svg(
            SVG_OPEN + "<defs><marker id='a'><path d='M0 0'/></marker></defs>"
            "<path d='M0 0 H9' marker-end='url(#a)'/><use xmlns:xlink='http://www.w3.org/1999/xlink' xlink:href='#a'/></svg>",
            'gp-Q01')
        self.assertEqual(result.errors, [])
        self.assertIn('id="gp-Q01-a"', result.svg)
        self.assertIn('marker-end="url(#gp-Q01-a)"', result.svg)
        self.assertIn('href="#gp-Q01-a"', result.svg)


class GradingTests(unittest.TestCase):
    def test_integer_format(self):
        integer = {'type': 'integer', 'answers': [7]}
        self.assertTrue(grade(integer, '07').correct)
        with self.assertRaises(InvalidSubmission):
            grade(integer, '7.0')
        with self.assertRaises(InvalidSubmission) as empty:
            grade(integer, '  ')
        self.assertTrue(empty.exception.incomplete)

    def test_decimal_tolerance_and_percent_units(self):
        decimal = {'type': 'decimal', 'answers': ['0.1'], 'tolerance': 0.05}
        self.assertTrue(grade(decimal, '.14').correct)
        self.assertFalse(grade(decimal, '0.16').correct)
        with self.assertRaises(InvalidSubmission):
            grade(decimal, '1/2')
        self.assertTrue(grade({'type': 'percent', 'answers': [25]}, '25.0').correct)

    def test_fraction_modes_and_guidance(self):
        equivalent = {'type': 'fraction', 'answers': ['1/2']}
        self.assertTrue(grade(equivalent, {'n': '2', 'd': '4'}).correct)
        simplest = {'type': 'fraction', 'mode': 'simplest', 'answers': ['1/2'],
                    'hints': [{'not_simplest': True, 'code': 'NS', 'message': 'Simplify.'}]}
        result = grade(simplest, {'n': '2', 'd': '4'})
        self.assertFalse(result.correct)
        self.assertEqual(result.hint['code'], 'NS')
        with self.assertRaises(InvalidSubmission) as zero:
            grade(equivalent, {'n': '1', 'd': '0'})
        self.assertIn('zero', zero.exception.guidance)
        with self.assertRaises(InvalidSubmission):
            grade(equivalent, {'n': '1', 'd': ''})

    def test_mixed_requires_proper_part(self):
        mixed = {'type': 'mixed', 'answers': ['1 1/4']}
        self.assertTrue(grade(mixed, {'w': '1', 'n': '2', 'd': '8'}).correct)
        with self.assertRaises(InvalidSubmission):
            grade(mixed, {'w': '1', 'n': '5', 'd': '4'})

    def test_hints_match_in_order(self):
        integer = {'type': 'integer', 'answers': [3], 'hints': [
            {'sign_error': True, 'code': 'SIGN', 'message': 'm'},
            {'between': {'min': -9, 'max': 9}, 'code': 'RANGE', 'message': 'm'},
        ]}
        self.assertEqual(grade(integer, '-3').hint['code'], 'SIGN')
        self.assertEqual(grade(integer, '5').hint['code'], 'RANGE')
        self.assertIsNone(grade(integer, '50').hint)
        self.assertEqual(grade(integer, '3').value.number, Fraction(3))

    def test_choice(self):
        choice = find_input(EXAMPLE, 'where')
        self.assertTrue(grade(choice, 'B').correct)
        self.assertEqual(grade(choice, 'A').hint['code'], 'BELOW_ONE')
        with self.assertRaises(InvalidSubmission):
            grade(choice, 'Z')


class ValidationTests(unittest.TestCase):
    def validate(self, mutate):
        doc = copy.deepcopy(EXAMPLE)
        mutate(doc)
        return validate_document(doc)

    def assert_error(self, mutate, question, path, fragment):
        result = self.validate(mutate)
        self.assertTrue(any(e['question'] == question and e['path'] == path and fragment in e['message']
                            for e in result.errors), result.errors)

    def test_example_is_valid_without_warnings(self):
        result = validate_document(EXAMPLE)
        self.assertEqual((result.errors, result.warnings), ([], []))
        self.assertEqual(sorted(result.svgs), [0, 1, 2, 3])

    def test_schema_errors_report_question_and_path(self):
        self.assert_error(lambda d: find_input(d, 'product1').update({'answers': ['12']}),
                          'Q02', 'questions[1].inputs[1].answers[0]', 'integer')

    def test_semantic_errors(self):
        self.assert_error(lambda d: d['questions'][0]['inputs'][1].update({'id': 'triangle'}),
                          'Q01', 'questions[0].inputs[1].id', 'Duplicate input id')
        self.assert_error(lambda d: d['questions'][0].update({'content': ['$x = {{total}}$']}),
                          'Q01', 'questions[0].content[0]', 'outside $')
        self.assert_error(lambda d: d['questions'][0].update({'content': ['Total']}),
                          'Q01', 'questions[0].inputs[2]', 'is not placed')
        self.assert_error(lambda d: find_input(d, 'triangle')['overlay'].update({'x': 340}),
                          'Q01', 'questions[0].inputs[0].overlay', 'outside the SVG viewBox')
        self.assert_error(lambda d: find_input(d, 'first_error').update({'answers': ['s9']}),
                          'Q04', 'questions[3].inputs[0].answers[0]', 'not an option id')
        self.assert_error(lambda d: find_input(d, 'as_fraction').update({'answers': ['10/8']}),
                          'Q03', 'questions[2].inputs[1].answers[0]', 'simplest form')
        self.assert_error(lambda d: d['questions'][0]['visual'].update({'svg': SVG_OPEN + '<script/></svg>'}),
                          'Q01', 'questions[0].visual.svg', '<script>')

    def test_guided_step_errors(self):
        def step(index, **changes):
            return lambda d: d['questions'][1]['steps'][index].update(changes)
        self.assert_error(step(0, inputs=['q_tens', 'nope']), 'Q02', 'questions[1].steps[0].inputs[1]', 'does not name an input')
        self.assert_error(step(1, inputs=['q_tens']), 'Q02', 'questions[1].steps[1].inputs[0]', 'more than once')
        self.assert_error(step(1, inputs=['q_tens']), 'Q02', 'questions[1].inputs[1]', 'not used in any step')
        self.assert_error(step(0, prompt='Other'), 'Q02', 'questions[1].steps[0].prompt', 'checklist')
        self.assert_error(step(0, show=['missing']), 'Q02', 'questions[1].steps[0].show[0]', 'no element with id')
        self.assert_error(step(0, quiet=True), 'Q02', 'questions[1].steps[0]', 'without a prompt')
        self.assert_error(step(0, arrow_from={'x': 999, 'y': 0}), 'Q02', 'questions[1].steps[0].arrow_from', 'outside')
        self.assert_error(lambda d: find_input(d, 'q_tens').pop('second_hint'), 'Q02', 'questions[1].inputs[0]', 'needs a second_hint')
        self.assert_error(lambda d: find_input(d, 'total').update({'second_hint': 'x'}), 'Q01', 'questions[0].inputs[2]', 'only for questions with steps')

    def test_fraction_part_placeholder_and_drawn_blank_warning(self):
        def mutate(d):
            question = d['questions'][0]
            question['content'] = ['$\\frac{1}{2} =$ {{6/total}}', '$x = \\square$']
        result = self.validate(mutate)
        self.assertEqual(result.errors, [])
        self.assertTrue(any(w['path'] == 'questions[0].content[1]' and 'drawn blank' not in w['message']
                            and 'where the number' in w['message'] for w in result.warnings), result.warnings)
        self.assert_error(lambda d: d['questions'][2].update({'content': ['{{3/as_fraction}}', '{{as_mixed}}']}),
                          'Q03', 'questions[2].content[0]', 'must be an integer')

    def test_warnings(self):
        result = self.validate(lambda d: (
            find_input(d, 'first_error')['options'].pop(),
            find_input(d, 'first_error')['hints'].pop(),
            find_input(d, 'triangle')['hints'].append({'equals': 36, 'code': 'X', 'message': 'm'}),
        ))
        messages = [w['message'] for w in result.warnings]
        self.assertEqual(result.errors, [])
        self.assertTrue(any('forced guess' in m for m in messages))
        self.assertTrue(any('never be shown' in m for m in messages))

    def test_shadowed_hint_warning(self):
        result = self.validate(lambda d: find_input(d, 'q_ones')['hints'].append(
            {'equals': 5, 'code': 'LATE', 'message': 'm'}))
        self.assertTrue(any(w['path'] == 'questions[1].inputs[3].hints[2]' and 'earlier hint' in w['message']
                            for w in result.warnings), result.warnings)


class GPModelTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.config.update(
            SQLALCHEMY_DATABASE_URI='sqlite://',
            SQLALCHEMY_ENGINE_OPTIONS={
                'execution_options': {'schema_translate_map': {GPExercise.__table__.schema: None}},
            },
        )
        db.init_app(self.app)
        self.context = self.app.app_context()
        self.context.push()
        db.metadata.create_all(db.engine, tables=[
            UserTable.__table__, MyWorkList.__table__, GPExercise.__table__,
            GPVersion.__table__, GPAttempt.__table__,
        ])

    def tearDown(self):
        db.session.remove()
        db.engine.dispose()
        self.context.pop()

    def test_only_one_current_attempt_per_student_and_gp(self):
        student = UserTable(username='s', user_role='student_new')
        exercise = GPExercise(title='GP', draft_json=EXAMPLE)
        db.session.add_all([student, exercise])
        db.session.flush()
        version = GPVersion(exercise_id=exercise.id, version=1, document=EXAMPLE)
        db.session.add(version)
        db.session.flush()

        def attempt(status):
            return GPAttempt(exercise_id=exercise.id, version_id=version.id, user_id=student.id,
                             status=status, state={})

        db.session.add_all([attempt('closed'), attempt('closed'), attempt('in_progress')])
        db.session.commit()
        db.session.add(attempt('completed'))
        with self.assertRaises(IntegrityError):
            db.session.commit()


if __name__ == '__main__':
    unittest.main()
