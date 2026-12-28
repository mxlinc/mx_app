"""Server-side parsing, grading and hint matching for GP inputs.

All numbers are exact: authored values go through Decimal/Fraction, never binary floats.
"""

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from math import gcd

NUMERIC_TYPES = {'integer', 'decimal', 'percent', 'fraction', 'mixed'}
MAX_RAW_LENGTH = 30

_INTEGER_RE = re.compile(r'^[+-]?\d+$')
_DECIMAL_RE = re.compile(r'^[+-]?(\d+(\.\d*)?|\.\d+)$')
_DIGITS_RE = re.compile(r'^\d+$')
_FRACTION_TEXT_RE = re.compile(r'^(-?\d+)/(\d+)$')
_MIXED_TEXT_RE = re.compile(r'^(\d+) (\d+)/(\d+)$')


class InvalidSubmission(ValueError):
    """Input that consumes no try. ``guidance`` is shown to the student."""

    def __init__(self, guidance, incomplete=False):
        super().__init__(guidance)
        self.guidance = guidance
        self.incomplete = incomplete


@dataclass(frozen=True)
class Value:
    """A parsed answer: ``number`` for numeric types, ``choice`` for choice inputs."""
    number: Fraction = None
    choice: str = None
    written: str = ''
    numerator: int = None
    denominator: int = None

    @property
    def normalized(self):
        if self.choice is not None:
            return self.choice
        return str(self.number)


@dataclass(frozen=True)
class GradeResult:
    value: Value
    correct: bool
    hint: dict = None


# ── Authored values ──────────────────────────────────────────────────────

def _decimal_fraction(value):
    try:
        return Fraction(Decimal(str(value)))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f'Not a decimal number: {value!r}') from exc


def parse_authored(input_type, value):
    """Parse an answer or hint value as written in the GP document."""
    if input_type == 'choice':
        return Value(choice=value, written=value)
    if input_type == 'integer':
        return Value(number=Fraction(int(value)), written=str(value))
    if input_type in ('decimal', 'percent'):
        return Value(number=_decimal_fraction(value), written=str(value))
    if input_type == 'fraction':
        match = _FRACTION_TEXT_RE.match(value)
        if not match or int(match.group(2)) == 0:
            raise ValueError(f'Not a fraction: {value!r}')
        n, d = int(match.group(1)), int(match.group(2))
        return Value(number=Fraction(n, d), written=value, numerator=n, denominator=d)
    if input_type == 'mixed':
        match = _MIXED_TEXT_RE.match(value)
        if not match or int(match.group(3)) == 0:
            raise ValueError(f'Not a mixed number: {value!r}')
        w, n, d = (int(g) for g in match.groups())
        return Value(number=w + Fraction(n, d), written=value, numerator=n, denominator=d)
    raise ValueError(f'Unsupported input type: {input_type!r}')


# ── Student submissions ──────────────────────────────────────────────────

def _text(raw):
    if raw is None:
        return ''
    if isinstance(raw, bool) or not isinstance(raw, (str, int)):
        raise InvalidSubmission('Enter a number.')
    text = str(raw).strip()
    if len(text) > MAX_RAW_LENGTH:
        raise InvalidSubmission('That answer is too long.')
    return text


def _part(raw, name):
    if not isinstance(raw, dict):
        raise InvalidSubmission('Fill in every box.', incomplete=True)
    return _text(raw.get(name))


def parse_submission(input_def, raw):
    """Parse a student's raw input. Raises InvalidSubmission for input that consumes no try."""
    input_type = input_def['type']

    if input_type == 'choice':
        option_ids = {option['id'] for option in input_def['options']}
        if not isinstance(raw, str) or raw not in option_ids:
            raise InvalidSubmission('Select one of the options.')
        return Value(choice=raw, written=raw)

    if input_type == 'integer':
        text = _text(raw)
        if not text:
            raise InvalidSubmission('Enter a whole number.', incomplete=True)
        if not _INTEGER_RE.match(text):
            raise InvalidSubmission('Enter a whole number, using digits only.')
        return Value(number=Fraction(int(text)), written=text)

    if input_type in ('decimal', 'percent'):
        text = _text(raw)
        if not text:
            raise InvalidSubmission('Enter a number.', incomplete=True)
        if '/' in text:
            raise InvalidSubmission('Write a decimal number, not a fraction.')
        if ',' in text or ' ' in text:
            raise InvalidSubmission('Write the number without commas or spaces.')
        if not _DECIMAL_RE.match(text):
            raise InvalidSubmission('Enter a number, such as 0.5.')
        return Value(number=Fraction(Decimal(text)), written=text)

    if input_type == 'fraction':
        n_text, d_text = _part(raw, 'n'), _part(raw, 'd')
        if not n_text or not d_text:
            raise InvalidSubmission('Fill in the numerator and the denominator.', incomplete=True)
        if not _INTEGER_RE.match(n_text):
            raise InvalidSubmission('The numerator must be a whole number.')
        if d_text.startswith('-'):
            raise InvalidSubmission('Put a negative sign on the numerator, not the denominator.')
        if not _DIGITS_RE.match(d_text.lstrip('+')):
            raise InvalidSubmission('The denominator must be a whole number.')
        n, d = int(n_text), int(d_text)
        if d == 0:
            raise InvalidSubmission('The denominator can’t be zero.')
        if input_def.get('proper') and abs(n) >= d:
            raise InvalidSubmission('Enter a proper fraction: the numerator must be smaller than the denominator.')
        return Value(number=Fraction(n, d), written=f'{n_text}/{d_text}', numerator=n, denominator=d)

    if input_type == 'mixed':
        w_text, n_text, d_text = _part(raw, 'w'), _part(raw, 'n'), _part(raw, 'd')
        if not w_text or not n_text or not d_text:
            raise InvalidSubmission('Fill in the whole number, numerator and denominator.', incomplete=True)
        if not all(_DIGITS_RE.match(t) for t in (w_text, n_text, d_text)):
            raise InvalidSubmission('Use digits only in each box.')
        w, n, d = int(w_text), int(n_text), int(d_text)
        if d == 0:
            raise InvalidSubmission('The denominator can’t be zero.')
        if w < 1:
            raise InvalidSubmission('The whole number must be at least 1.')
        if n >= d:
            raise InvalidSubmission('The fraction part must be proper: make the numerator smaller than the denominator.')
        return Value(number=w + Fraction(n, d), written=f'{w_text} {n_text}/{d_text}', numerator=n, denominator=d)

    raise ValueError(f'Unsupported input type: {input_type!r}')


# ── Grading and hints ────────────────────────────────────────────────────

def _answers(input_def):
    return [parse_authored(input_def['type'], answer) for answer in input_def['answers']]


def _in_simplest_form(value):
    return value.numerator is None or gcd(abs(value.numerator), value.denominator) == 1


def _equal(a, b):
    if a.choice is not None or b.choice is not None:
        return a.choice == b.choice
    return a.number == b.number


def is_correct(input_def, value):
    answers = _answers(input_def)
    if input_def['type'] in ('decimal', 'percent') and 'tolerance' in input_def:
        tolerance = _decimal_fraction(input_def['tolerance'])
        return any(abs(value.number - answer.number) <= tolerance for answer in answers)
    matches = any(_equal(value, answer) for answer in answers)
    if matches and input_def['type'] == 'fraction' and input_def.get('mode') == 'simplest':
        return _in_simplest_form(value)
    return matches


def hint_matches(input_def, hint, value):
    """Return True when ``hint``'s single condition matches ``value``."""
    input_type = input_def['type']
    parse = lambda raw: parse_authored(input_type, raw)  # noqa: E731
    if 'equals' in hint:
        return _equal(value, parse(hint['equals']))
    if 'equals_exact' in hint:
        return value.written.strip() == str(hint['equals_exact']).strip()
    if 'any_of' in hint:
        return any(_equal(value, parse(item)) for item in hint['any_of'])
    if 'between' in hint:
        low, high = parse(hint['between']['min']).number, parse(hint['between']['max']).number
        return low <= value.number <= high
    if 'not_simplest' in hint:
        return (not _in_simplest_form(value)
                and any(value.number == answer.number for answer in _answers(input_def)))
    if 'sign_error' in hint:
        return value.number != 0 and any(-value.number == answer.number for answer in _answers(input_def))
    return False


def first_matching_hint(input_def, value):
    for hint in input_def.get('hints', []):
        if hint_matches(input_def, hint, value):
            return hint
    return None


def grade(input_def, raw):
    """Parse and grade one try. Raises InvalidSubmission when no try should be consumed."""
    value = parse_submission(input_def, raw)
    if is_correct(input_def, value):
        return GradeResult(value=value, correct=True)
    return GradeResult(value=value, correct=False, hint=first_matching_hint(input_def, value))


def evaluate_try(input_def, raw, try_number):
    """Apply the retry rules to one submission and return the client-facing result.

    Shapes (shared by admin preview and the student API):
      {"status": "invalid", "guidance", "incomplete"}       no try consumed
      {"status": "correct", "outcome": "independent"|"assisted"}
      {"status": "retry", "hint": {"code", "message"}}      wrong, with another try left
      {"status": "revealed", "outcome": "incorrect", "answer", "solution"}
    An input with a "second_hint" (guided steps) is revealed on the third wrong try, others on the second.
    The returned "grade" key holds the GradeResult for persistence and is not sent to clients.
    """
    try:
        result = grade(input_def, raw)
    except InvalidSubmission as exc:
        return {'status': 'invalid', 'guidance': exc.guidance, 'incomplete': exc.incomplete}
    if result.correct:
        return {'status': 'correct', 'outcome': 'independent' if try_number == 1 else 'assisted', 'grade': result}
    if try_number == 1:
        hint = result.hint or {'code': None, 'message': input_def['default_hint']}
        return {'status': 'retry', 'hint': {'code': hint['code'], 'message': hint['message']}, 'grade': result}
    if try_number == 2 and 'second_hint' in input_def:
        code = result.hint['code'] if result.hint else None
        return {'status': 'retry', 'hint': {'code': code, 'message': input_def['second_hint']}, 'grade': result}
    return {'status': 'revealed', 'outcome': 'incorrect', 'answer': input_def['answers'][0],
            'solution': input_def['solution'], 'grade': result}
