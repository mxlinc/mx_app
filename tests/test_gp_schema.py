import copy
import json
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = json.loads((ROOT / 'static' / 'schemas' / 'gp-1.0.schema.json').read_text(encoding='utf-8'))
EXAMPLE = json.loads((ROOT / 'Client' / 'GP_EXAMPLE.json').read_text(encoding='utf-8'))
VALIDATOR = Draft202012Validator(SCHEMA)


def find_input(doc, input_id):
    for question in doc['questions']:
        for item in question['inputs']:
            if item['id'] == input_id:
                return item
    raise KeyError(input_id)


class GPSchemaTests(unittest.TestCase):
    def assert_invalid(self, mutate):
        doc = copy.deepcopy(EXAMPLE)
        mutate(doc)
        self.assertTrue(list(VALIDATOR.iter_errors(doc)), 'mutated document should be invalid')

    def test_schema_is_valid_and_example_passes(self):
        Draft202012Validator.check_schema(SCHEMA)
        self.assertEqual([e.message for e in VALIDATOR.iter_errors(EXAMPLE)], [])

    def test_hint_with_two_conditions_is_rejected(self):
        self.assert_invalid(lambda d: find_input(d, 'triangle')['hints'][0].update({'between': {'min': 1, 'max': 2}}))

    def test_not_simplest_only_on_fractions(self):
        self.assert_invalid(lambda d: find_input(d, 'triangle')['hints'].append(
            {'not_simplest': True, 'code': 'X', 'message': 'm'}))

    def test_choice_cannot_mix_regions_and_buttons(self):
        self.assert_invalid(lambda d: find_input(d, 'where')['options'][0].pop('region'))

    def test_choice_hints_reject_numeric_conditions(self):
        self.assert_invalid(lambda d: find_input(d, 'first_error')['hints'].append(
            {'sign_error': True, 'code': 'X', 'message': 'm'}))

    def test_answer_formats_follow_type(self):
        self.assert_invalid(lambda d: find_input(d, 'as_fraction').update({'answers': ['3/0']}))
        self.assert_invalid(lambda d: find_input(d, 'as_mixed').update({'answers': ['0 1/4']}))
        self.assert_invalid(lambda d: find_input(d, 'triangle').update({'answers': [36.5]}))

    def test_type_specific_settings_are_rejected_elsewhere(self):
        self.assert_invalid(lambda d: find_input(d, 'triangle').update({'mode': 'simplest'}))
        self.assert_invalid(lambda d: find_input(d, 'where').update({'overlay': {'x': 0, 'y': 0, 'width': 1, 'height': 1}}))

    def test_required_feedback_and_app_owned_fields(self):
        self.assert_invalid(lambda d: find_input(d, 'total').pop('solution'))
        self.assert_invalid(lambda d: find_input(d, 'total').pop('default_hint'))
        self.assert_invalid(lambda d: d.update({'gp_code': 'GP-0001'}))


if __name__ == '__main__':
    unittest.main()
