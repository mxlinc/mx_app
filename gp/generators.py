"""Generate guided GP questions from their numbers.

A generator returns an ordinary question (see Client/GP_AUTHORING.md), so the result can be
validated, reviewed and edited like a hand-written one.
"""

DIVISION_CHECKLIST = ['How many times?', 'What do you get?', 'How much is left?', 'What do you bring next?']

# Long division layout in viewBox units: one digit per column, one row per written number.
_WIDTH, _HEIGHT = 240, 300
_REMAINDER_HEIGHT = 332  # room for an arrow from below
_EQUATION_SIZE = 24  # printed and typed parts of the final equation share one size and baseline
_TENS, _ONES, _PITCH = 90, 126, 36
_BOX_HEIGHT = 34
_ROWS = {'quotient': 34, 'dividend': 76, 'product1': 116, 'left1': 158, 'product2': 198, 'left2': 240, 'answer': 284}
_WORDS = ['zero', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine']
_BLUE, _GREEN = '#1f4e79', '#2e7d32'


def _times(count):
    return 'one time' if count == 1 else f'{_WORDS[count]} times'


def _multiples(number, count):
    return ', '.join(str(number * n) for n in range(1, count + 1))


def _overlay(row, column, digits=1):
    return {'x': column - _PITCH // 2, 'y': _ROWS[row] - 25, 'width': _PITCH * digits, 'height': _BOX_HEIGHT}


def _equation_box(x, width):
    return {'x': x, 'y': _ROWS['answer'] - 23.5, 'width': width, 'height': _BOX_HEIGHT}


def _integer(input_id, label, answer, overlay, hints, default_hint, second_hint, solution):
    """``hints`` is a list of (wrong value, code, message); values the box cannot hold are dropped."""
    seen, kept = {answer}, []
    for value, code, message in hints:
        if value in seen or value < 0 or len(str(value)) > len(str(answer)):
            continue
        seen.add(value)
        kept.append({'equals': value, 'code': code, 'message': message})
    return {
        'id': input_id, 'label': label, 'type': 'integer', 'overlay': overlay, 'answers': [answer],
        'hints': kept, 'default_hint': default_hint, 'second_hint': second_hint, 'solution': solution,
    }


def _times_input(input_id, label, divisor, part, overlay):
    answer = part // divisor
    hints = [(0, 'TOO_SMALL', f'{part} is big enough to fit at least one {divisor}. Count by {divisor}s.')]
    for value in range(1, 10):
        product = divisor * value
        if value > answer:
            hints.append((value, 'TOO_BIG', f'{divisor} × {value} = {product}, which is more than {part}. Try a smaller number.'))
        else:
            hints.append((value, 'TOO_SMALL', f'{divisor} × {value} = {product}. You can fit in more {divisor}s before you pass {part}.'))
    fits, over = divisor * answer, divisor * (answer + 1)
    if fits == part:
        working = f'{divisor} × {answer} = {fits}, which is exactly {part}'
    else:
        working = f'{divisor} × {answer} = {fits}, and {divisor} × {answer + 1} = {over} is too big'
    return _integer(
        input_id, label, answer, overlay, hints,
        f'Count by {divisor}s and stop before you pass {part}.',
        f'{working}. So how many times does {divisor} go into {part}?',
        f'{divisor} goes into {part} {_times(answer)}, because {working}.')


def _product_input(input_id, label, divisor, count, part, overlay):
    answer = divisor * count
    hints = [
        (divisor + count, 'ADDED', f'It looks like you added. Multiply instead: {divisor} × {count}.'),
        (divisor * (count - 1), 'ONE_GROUP_OFF', f'That is {divisor} × {count - 1}. You need one more {divisor}.'),
        (divisor * (count + 1), 'ONE_GROUP_OFF', f'That is {divisor} × {count + 1}. That is one {divisor} too many.'),
        (part, 'COPIED', f'{part} is the number you are dividing. Work out {divisor} × {count}.'),
    ]
    if count == 1:
        default, second = f'How much is one group of {divisor}?', f'Any number times 1 stays the same. What is {divisor} × 1?'
    else:
        default = f'Count by {divisor}s, {_times(count)}.'
        second = f'Count by {divisor}s, {_times(count)}: {_multiples(divisor, count)}. What is {divisor} × {count}?'
    return _integer(input_id, label, answer, overlay, hints, default, second, f'{divisor} × {count} = {answer}.')


def _left_input(input_id, label, part, product, overlay):
    answer = part - product
    if answer == 0:
        default = 'The two numbers are the same. What is left when you take all of it away?'
        second = f'If you have {part} and take away all {product}, nothing is left. Which number means nothing?'
    else:
        default = f'Start at {product} and count up to {part}.'
        counted = ', '.join(str(n) for n in range(product + 1, part + 1))
        second = f'Count up from {product} to {part}: {counted}. How many numbers did you count?'
    hints = [
        (part + product, 'ADDED', f'It looks like you added. Take away instead: {part} − {product}.'),
        (product, 'COPIED', f'{product} is the number you are taking away. Work out {part} − {product}.'),
        (part, 'COPIED', f'{part} is what you started with. Now take away {product}.'),
    ]
    return _integer(input_id, label, answer, overlay, hints, default, second, f'{part} − {product} = {answer}.')


def _division_svg(dividend, divisor):
    tens, ones = str(dividend)
    height, remainder_label = _HEIGHT, ''
    if dividend % divisor:
        height = _REMAINDER_HEIGHT
        remainder_label = f"<text x='183' y='{_ROWS['answer']}' text-anchor='middle'>R</text>"

    def digit(value, x, row):
        return f"<text x='{x}' y='{_ROWS[row]}'>{value}</text>"

    def subtract(group, row, line_y):
        return (f"<g id='{group}'><text x='60' y='{_ROWS[row]}' fill='{_BLUE}'>−</text>"
                f"<path d='M52 {line_y} H150' stroke='{_BLUE}' stroke-width='2'/></g>")

    return (
        f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 {_WIDTH} {height}'>"
        "<g font-family='Courier New, monospace' font-size='30' font-weight='bold' text-anchor='middle'>"
        + digit(divisor, 34, 'dividend') + digit(tens, _TENS, 'dividend') + digit(ones, _ONES, 'dividend')
        + "<path d='M52 86 Q68 66 58 47 H150' fill='none' stroke='black' stroke-width='2'/>"
        + subtract('subtract1', 'product1', 127) + subtract('subtract2', 'product2', 209) + '</g>'
        + f"<g id='finish' font-family='Courier New, monospace' font-size='{_EQUATION_SIZE}' font-weight='bold' fill='{_BLUE}'>"
        f"<text x='150' y='{_ROWS['left2'] - 2}' font-family='sans-serif' font-size='17' fill='{_GREEN}'>left over</text>"
        f"<text x='122' y='{_ROWS['answer']}' text-anchor='end'>{dividend} ÷ {divisor} =</text>{remainder_label}</g></svg>")


def long_division(dividend, divisor, question_id):
    """Guided two-digit ÷ one-digit long division: two rounds of the checklist questions.

    With no more digits, the second round ends after "How much is left?": the last number is labelled
    "left over" and the student writes the quotient, and the remainder when there is one. Only problems
    with a two-digit answer and something left after the first round are accepted.
    """
    problem = f'{dividend} ÷ {divisor}'
    if not (10 <= dividend <= 99 and 2 <= divisor <= 9):
        raise ValueError(f'{problem}: use a two-digit number divided by 2 to 9.')
    tens, ones = divmod(dividend, 10)
    if tens < divisor:
        raise ValueError(f'{problem}: the answer must have two digits.')
    count1, left1 = divmod(tens, divisor)
    if not left1:
        raise ValueError(f'{problem}: something must be left after the first round.')
    product1 = divisor * count1
    part2 = left1 * 10 + ones
    count2, remainder = divmod(part2, divisor)
    product2 = divisor * count2
    quotient = dividend // divisor
    answer_text = f'{problem} = {quotient}' + (f' remainder {remainder}' if remainder else ', with nothing left over')

    inputs = [
        _times_input('times1', 'First digit of the answer', divisor, tens, _overlay('quotient', _TENS)),
        _product_input('product1', 'First number to take away', divisor, count1, tens, _overlay('product1', _TENS)),
        _left_input('left1', 'What is left first', tens, product1, _overlay('left1', _TENS)),
        _integer(
            'bring1', 'Digit to bring down', ones, _overlay('left1', _ONES),
            [(tens, 'USED_DIGIT', f'You have already used the {tens}. Take the digit after it.'),
             (left1, 'COPIED', f'{left1} is what was left. Bring down the next digit of {dividend}.'),
             (divisor, 'DIVISOR', f'{divisor} is the number you are dividing by. Look inside {dividend}.')],
            f'Look at {dividend}. You have used the {tens}. Which digit comes next?',
            f'Follow the arrow down from the last digit of {dividend}. Which digit is it?',
            f'After {tens}, the next digit in {dividend} is {ones}. Bring it down to make {part2}.'),
        _times_input('times2', 'Second digit of the answer', divisor, part2, _overlay('quotient', _ONES)),
        _product_input('product2', 'Second number to take away', divisor, count2, part2,
                       _overlay('product2', _TENS, 2) if product2 > 9 else _overlay('product2', _ONES)),
        _left_input('left2', 'What is left at the end', part2, product2, _overlay('left2', _ONES)),
        _integer(
            'answer', 'Quotient' if remainder else 'Final answer', quotient, _equation_box(128, 40),
            [(count2 * 10 + count1, 'REVERSED', 'Those are the right digits. Read the top number from left to right.'),
             (part2, 'WRONG_ROW', f'{part2} is part of your working. The answer is the number on top.')],
            'Look at the number you wrote on top. Read it from left to right.',
            f'The digits on top are {count1} and then {count2}. Put them together.',
            f'{answer_text}.'),
    ]
    if remainder:
        inputs.append(_integer(
            'remainder', 'Remainder', remainder, _equation_box(195, 28),
            [(divisor, 'DIVISOR', f'{divisor} is the number you divided by. The remainder is what was left at the end.'),
             (left1, 'FIRST_LEFT', f'{left1} was left after the first round. Look at the very bottom of your work.'),
             (count2, 'QUOTIENT_DIGIT', f'{count2} is part of the quotient. Look at the very bottom of your work.')],
            'The remainder is what was left at the end. Look at the bottom of your work.',
            f'You took {product2} away from {part2}. What was left?',
            f'{part2} − {product2} = {remainder}, so the remainder is {remainder}.'))

    for item in inputs:
        if item['id'] in ('answer', 'remainder'):
            item['text_size'] = _EQUATION_SIZE

    times, get, left, bring = DIVISION_CHECKLIST

    def step(input_id, ask, prompt, arrow, show=None):
        item = {'ask': ask, 'inputs': [input_id], 'prompt': prompt, 'arrow_from': {'x': arrow[0], 'y': arrow[1]}}
        if show:
            item['show'] = [show]
        return item

    def beside(row):
        return 228, _ROWS[row] - 8

    steps = [
        step('times1', f'How many times does {divisor} go into {tens}?', times, beside('quotient')),
        step('product1', f'{divisor} × {count1} = ?', get, beside('product1')),
        step('left1', f'{tens} − {product1} = ?', left, beside('left1'), 'subtract1'),
        step('bring1', f'Which digit comes after the {tens} in {dividend}?', bring, (_ONES, _ROWS['dividend'] + 8)),
        step('times2', f'How many times does {divisor} go into {part2}?', times, beside('quotient')),
        step('product2', f'{divisor} × {count2} = ?', get, beside('product2')),
        step('left2', f'{part2} − {product2} = ?', left, beside('left2'), 'subtract2'),
    ]
    arrow = (178, _REMAINDER_HEIGHT - 4) if remainder else beside('answer')
    steps.append({
        'ask': f'There are no more digits to bring down, and {remainder} is left over. Write the quotient'
               + (' and the remainder.' if remainder else '.'),
        'quiet': True, 'skipped_note': 'No more digits',
        'inputs': ['answer', 'remainder'] if remainder else ['answer'],
        'arrow_from': {'x': arrow[0], 'y': arrow[1]}, 'show': ['finish'],
    })
    return {
        'id': question_id,
        'instruction': f'Use long division to solve {problem}.',
        'hide_instruction': True,
        'checklist': DIVISION_CHECKLIST,
        'visual': {
            'description': f'Long division: {dividend} divided by {divisor}. The answer goes on top and the working goes underneath.',
            'svg': _division_svg(dividend, divisor),
        },
        'steps': steps,
        'inputs': inputs,
    }


def long_division_document(problems, title):
    """A complete GP document from (dividend, divisor) pairs."""
    leftovers = {bool(dividend % divisor) for dividend, divisor in problems if divisor}
    ending = {(False,): 'with no remainder', (True,): 'with a remainder'}.get(tuple(leftovers), 'with and without remainders')
    objective = f'Divide a two-digit number by a one-digit number using long division, {ending}'
    questions = []
    for number, (dividend, divisor) in enumerate(problems, 1):
        question = long_division(dividend, divisor, f'Q{number:02d}')
        questions.append({'id': question.pop('id'), 'objective': objective, **question})
    return {'schema_version': '1.0', 'title': title, 'objectives': [objective], 'questions': questions}
