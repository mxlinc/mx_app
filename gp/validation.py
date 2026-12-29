"""GP document validation: JSON Schema plus the rules the schema cannot express.

See Client/GP_AUTHORING.md. Errors and warnings are dicts of
``{"question": <question id or None>, "path": "questions[1].inputs[0]", "message": ...}``.
"""

import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from math import gcd
from pathlib import Path

from jsonschema import Draft202012Validator
from jsonschema.exceptions import best_match

from gp.grading import hint_matches, parse_authored
from gp.svg import sanitize_svg

SCHEMA_PATH = Path(__file__).resolve().parents[1] / 'static' / 'schemas' / 'gp-1.0.schema.json'
MAX_VIEWBOX_WIDTH = 400
MAX_MESSAGE_LENGTH = 200

_PLACEHOLDER_RE = re.compile(r'\{\{\s*([^{}]*?)\s*\}\}')
_MATH_RE = re.compile(r'\$\$.+?\$\$|\$[^$]+?\$', re.DOTALL)
_ID_RE = re.compile(r'^[A-Za-z][A-Za-z0-9_]{0,31}$')
_TRUE_FALSE = {'true', 'false'}
# A drawn blank (□, \square, \Box, ___) means the answer box is not where the missing number is.
_BLANK_RE = re.compile(r'\\square|\\Box|□|_{3,}')
_BLANK_WARNING = ('Do not draw a blank and ask for the number separately; put the input where the number '
                  'is missing ({{id}} inline, {{4/id}} or {{id/15}} in a fraction, or an overlay on the diagram).')


@dataclass
class ValidationResult:
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    svgs: dict = field(default_factory=dict)  # question index -> sanitized SVG

    @property
    def ok(self):
        return not self.errors


@lru_cache(maxsize=1)
def _validator():
    schema = json.loads(SCHEMA_PATH.read_text(encoding='utf-8'))
    return Draft202012Validator(schema)


def format_path(parts):
    path = ''
    for part in parts:
        if isinstance(part, int):
            path += f'[{part}]'
        else:
            path += f'.{part}' if path else str(part)
    return path


def _question_id(doc, parts):
    parts = list(parts)
    if len(parts) >= 2 and parts[0] == 'questions' and isinstance(parts[1], int):
        questions = doc.get('questions') if isinstance(doc, dict) else None
        if isinstance(questions, list) and parts[1] < len(questions):
            question = questions[parts[1]]
            if isinstance(question, dict) and isinstance(question.get('id'), str):
                return question['id']
    return None


def _shorten(message):
    return message if len(message) <= MAX_MESSAGE_LENGTH else message[:MAX_MESSAGE_LENGTH - 1] + '…'


def _schema_errors(doc):
    found = {}
    for error in _validator().iter_errors(doc):
        detail = best_match(error.context) if error.context else error
        parts = list(detail.absolute_path)
        entry = {
            'question': _question_id(doc, parts),
            'path': format_path(parts),
            'message': _shorten(detail.message),
        }
        found.setdefault((entry['path'], entry['message']), entry)
    return sorted(found.values(), key=lambda e: e['path'])


def _rect_inside(rect, view_box):
    vx, vy, vw, vh = view_box
    return (rect['x'] >= vx and rect['y'] >= vy
            and rect['x'] + rect['width'] <= vx + vw
            and rect['y'] + rect['height'] <= vy + vh)


def _rects_overlap(a, b):
    return (a['x'] < b['x'] + b['width'] and b['x'] < a['x'] + a['width']
            and a['y'] < b['y'] + b['height'] and b['y'] < a['y'] + a['height'])


class _Checker:
    def __init__(self, doc):
        self.doc = doc
        self.result = ValidationResult()

    def error(self, question_id, parts, message):
        self.result.errors.append({'question': question_id, 'path': format_path(parts), 'message': message})

    def warn(self, question_id, parts, message):
        self.result.warnings.append({'question': question_id, 'path': format_path(parts), 'message': message})

    def run(self):
        seen_questions = set()
        for q_index, question in enumerate(self.doc['questions']):
            qid = question['id']
            base = ['questions', q_index]
            if qid in seen_questions:
                self.error(qid, base + ['id'], f'Duplicate question id "{qid}".')
            seen_questions.add(qid)
            self.check_question(q_index, question, base)
        return self.result

    def check_question(self, q_index, question, base):
        qid = question['id']
        view_box = None
        svg_ids = set()
        if 'visual' in question:
            sanitized = sanitize_svg(question['visual']['svg'], scope=f'gp-{qid}')
            for message in sanitized.errors:
                self.error(qid, base + ['visual', 'svg'], message)
            view_box = sanitized.view_box
            svg_ids = sanitized.ids
            if sanitized.svg:
                self.result.svgs[q_index] = sanitized.svg
            if view_box and view_box[2] > MAX_VIEWBOX_WIDTH:
                self.warn(qid, base + ['visual', 'svg'],
                          f'viewBox width {view_box[2]:g} exceeds {MAX_VIEWBOX_WIDTH}; the diagram may be small on phones.')

        inputs = question['inputs']
        input_ids = {}
        for i_index, input_def in enumerate(inputs):
            if input_def['id'] in input_ids:
                self.error(qid, base + ['inputs', i_index, 'id'], f'Duplicate input id "{input_def["id"]}".')
            input_ids.setdefault(input_def['id'], i_index)

        placeholder_counts = self.check_text(question, base, input_ids)
        self.check_steps(question, base, input_ids, view_box, svg_ids)

        for i_index, input_def in enumerate(inputs):
            self.check_input(question, base + ['inputs', i_index], input_def, view_box,
                             placeholder_counts.get(input_def['id'], 0))

    def check_steps(self, question, base, input_ids, view_box, svg_ids):
        qid = question['id']
        guided = 'steps' in question
        for i_index, input_def in enumerate(question['inputs']):
            if guided != ('second_hint' in input_def):
                self.error(qid, base + ['inputs', i_index],
                           f'Input "{input_def["id"]}" needs a second_hint because this question has steps.' if guided
                           else 'second_hint is only for questions with steps.')
        if not guided:
            return
        used = set()
        for s_index, step in enumerate(question['steps']):
            parts = base + ['steps', s_index]
            for n, input_id in enumerate(step['inputs']):
                if input_id not in input_ids:
                    self.error(qid, parts + ['inputs', n], f'"{input_id}" does not name an input in this question.')
                elif input_id in used:
                    self.error(qid, parts + ['inputs', n], f'Input "{input_id}" is used more than once in steps.')
                used.add(input_id)
            if 'prompt' in step and step['prompt'] not in question.get('checklist', []):
                self.error(qid, parts + ['prompt'], 'The prompt must be one of the lines in checklist.')
            if 'prompt' in step and ('quiet' in step or 'skipped_note' in step):
                self.error(qid, parts, 'quiet and skipped_note are only for steps without a prompt.')
            if 'visual' not in question and ('arrow_from' in step or 'show' in step):
                self.error(qid, parts, 'arrow_from and show need a question visual.')
            elif view_box:
                if 'arrow_from' in step and not _rect_inside({**step['arrow_from'], 'width': 0, 'height': 0}, view_box):
                    self.error(qid, parts + ['arrow_from'], 'The arrow starts outside the SVG viewBox.')
                for n, svg_id in enumerate(step.get('show', [])):
                    if svg_ids and svg_id not in svg_ids:
                        self.error(qid, parts + ['show', n], f'The SVG has no element with id "{svg_id}".')
        for input_id, i_index in input_ids.items():
            if input_id not in used:
                self.error(qid, base + ['inputs', i_index], f'Input "{input_id}" is not used in any step.')

    def check_text(self, question, base, input_ids):
        qid = question['id']
        counts = {}
        for line_index, line in enumerate(question.get('content', [])):
            parts = base + ['content', line_index]
            for math in _MATH_RE.findall(line):
                if _PLACEHOLDER_RE.search(math):
                    self.error(qid, parts, 'Placeholders must be outside $…$ math.')
            for name in _PLACEHOLDER_RE.findall(_MATH_RE.sub('', line)):
                fixed = None
                if '/' in name:
                    # {{4/den}} or {{num/15}}: a fraction with one given part and one integer input.
                    top, _, bottom = (part.strip() for part in name.partition('/'))
                    if top.isdigit() != bottom.isdigit():
                        fixed, name = (top, bottom) if top.isdigit() else (bottom, top)
                if not _ID_RE.match(name) or name not in input_ids:
                    self.error(qid, parts, f'Placeholder {{{{{name}}}}} does not name an input in this question.')
                    continue
                if fixed is not None and question['inputs'][input_ids[name]]['type'] != 'integer':
                    self.error(qid, parts, f'In {{{{n/id}}}} or {{{{id/n}}}}, input "{name}" must be an integer.')
                    continue
                counts[name] = counts.get(name, 0) + 1
            if _BLANK_RE.search(line):
                self.warn(qid, parts, _BLANK_WARNING)

        other_text = [(['instruction'], question['instruction'])]
        other_text += [(['steps', s, 'ask'], step['ask']) for s, step in enumerate(question.get('steps', []))]
        for i_index, input_def in enumerate(question['inputs']):
            prefix = ['inputs', i_index]
            other_text += [(prefix + ['label'], input_def['label']),
                           (prefix + ['default_hint'], input_def['default_hint']),
                           (prefix + ['second_hint'], input_def.get('second_hint', '')),
                           (prefix + ['solution'], input_def['solution'])]
            other_text += [(prefix + ['hints', h, 'message'], hint['message'])
                           for h, hint in enumerate(input_def.get('hints', []))]
            other_text += [(prefix + ['options', o, 'label'], option['label'])
                           for o, option in enumerate(input_def.get('options', []))]
        for parts, text in other_text:
            if _PLACEHOLDER_RE.search(text):
                self.error(qid, base + parts, 'Placeholders are only allowed in content lines.')
        if _BLANK_RE.search(question['instruction']):
            self.warn(qid, base + ['instruction'], _BLANK_WARNING)
        return counts

    def check_input(self, question, parts, input_def, view_box, placeholder_count):
        qid = question['id']
        input_type = input_def['type']
        options = input_def.get('options', [])
        regions = [option['region'] for option in options if 'region' in option]

        placements = placeholder_count + ('overlay' in input_def) + (1 if regions else 0)
        if placements != 1:
            detail = 'is not placed' if placements == 0 else 'is placed more than once'
            self.error(qid, parts, f'Input "{input_def["id"]}" {detail}; use exactly one placeholder, overlay or set of regions.')

        rects = []
        if 'overlay' in input_def:
            rects.append((parts + ['overlay'], input_def['overlay']))
        rects += [(parts + ['options', o, 'region'], option['region'])
                  for o, option in enumerate(options) if 'region' in option]
        if rects and 'visual' not in question:
            self.error(qid, parts, 'Overlays and regions need a question visual.')
        elif view_box:
            for rect_parts, rect in rects:
                if not _rect_inside(rect, view_box):
                    self.error(qid, rect_parts, 'Rectangle lies outside the SVG viewBox.')

        if input_type == 'choice':
            self.check_choice(qid, parts, input_def, regions)
        else:
            self.check_numeric(qid, parts, input_def)

        self.check_unreachable_hints(qid, parts, input_def)

    def check_choice(self, qid, parts, input_def, regions):
        options = input_def['options']
        option_ids = [option['id'] for option in options]
        if len(set(option_ids)) != len(option_ids):
            self.error(qid, parts + ['options'], 'Option ids must be unique within the input.')
        for a_index, answer in enumerate(input_def['answers']):
            if answer not in option_ids:
                self.error(qid, parts + ['answers', a_index], f'Answer "{answer}" is not an option id.')
        for h_index, hint in enumerate(input_def.get('hints', [])):
            values = [hint['equals']] if 'equals' in hint else hint.get('any_of', [])
            for value in values:
                if value not in option_ids:
                    self.error(qid, parts + ['hints', h_index], f'Hint refers to unknown option "{value}".')
        if len(options) == 2 and {o['label'].strip().lower() for o in options} != _TRUE_FALSE:
            self.warn(qid, parts + ['options'], 'Two options make the retry a forced guess; use 3 or more unless true/false.')
        for first in range(len(regions)):
            for second in range(first + 1, len(regions)):
                if _rects_overlap(regions[first], regions[second]):
                    self.warn(qid, parts + ['options'], 'Option regions overlap.')

    def check_numeric(self, qid, parts, input_def):
        input_type = input_def['type']
        for a_index, raw in enumerate(input_def['answers']):
            value = parse_authored(input_type, raw)
            a_parts = parts + ['answers', a_index]
            if input_type == 'fraction':
                if input_def.get('proper') and abs(value.numerator) >= value.denominator:
                    self.error(qid, a_parts, 'Answer must be a proper fraction because "proper" is true.')
                if input_def.get('mode') == 'simplest' and gcd(abs(value.numerator), value.denominator) != 1:
                    self.error(qid, a_parts, 'Answer must be in simplest form because mode is "simplest".')
            if input_type == 'mixed' and value.numerator >= value.denominator:
                self.error(qid, a_parts, 'The fractional part of a mixed number must be proper.')
        for h_index, hint in enumerate(input_def.get('hints', [])):
            if 'between' in hint:
                low = parse_authored(input_type, hint['between']['min']).number
                high = parse_authored(input_type, hint['between']['max']).number
                if low > high:
                    self.error(qid, parts + ['hints', h_index, 'between'], 'between.min must not exceed between.max.')

    def check_unreachable_hints(self, qid, parts, input_def):
        answers = [parse_authored(input_def['type'], raw) for raw in input_def['answers']]
        hints = input_def.get('hints', [])
        for h_index, hint in enumerate(hints):
            if any(hint_matches(input_def, hint, answer) for answer in answers):
                self.warn(qid, parts + ['hints', h_index], 'Hint matches a correct answer, so it can never be shown.')
                continue
            # A value-list hint is shadowed when every value it lists is caught by an earlier hint.
            listed = [hint['equals']] if 'equals' in hint else hint.get('any_of')
            if listed and h_index:
                values = [parse_authored(input_def['type'], raw) for raw in listed]
                if all(any(hint_matches(input_def, earlier, value) for earlier in hints[:h_index]) for value in values):
                    self.warn(qid, parts + ['hints', h_index], 'An earlier hint matches every value this hint lists, so it can never be shown.')


def validate_document(doc):
    """Validate a GP document. Semantic rules run only once the structure is valid."""
    errors = _schema_errors(doc)
    if errors:
        return ValidationResult(errors=errors)
    return _Checker(doc).run()
