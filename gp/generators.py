"""Generate guided GP questions from their numbers.

A generator returns an ordinary question (see Client/GP_AUTHORING.md), so the result can be
validated, reviewed and edited like a hand-written one.
"""

DIVISION_CHECKLIST = ['How many times?', 'What do you get?', 'How much is left?', 'What do you bring next?']

# Long division layout in viewBox units: one digit per column, one row per written number.
_WIDTH, _HEIGHT = 240, 300
_TENS, _ONES, _PITCH = 90, 126, 36
_BOX_HEIGHT = 34
_ROWS = {'quotient': 34, 'dividend': 76, 'product1': 116, 'left1': 158, 'product2': 198, 'left2': 240, 'answer': 284}
_WORDS = ['zero', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine']
_RED, _BLUE = '#9c1c1c', '#1f4e79'


def _times(count):
    return 'one time' if count == 1 else f'{_WORDS[count]} times'


def _multiples(number, count):
    return ', '.join(str(number * n) for n in range(1, count + 1))


def _overlay(row, column, digits=1):
    return {'x': column - _PITCH // 2, 'y': _ROWS[row] - 27, 'width': _PITCH * digits, 'height': _BOX_HEIGHT}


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

    def digit(value, x, row):
        return f"<text x='{x}' y='{_ROWS[row]}'>{value}</text>"

    def subtract(group, row, line_y):
        return (f"<g id='{group}'><text x='60' y='{_ROWS[row]}' fill='{_BLUE}'>−</text>"
                f"<path d='M52 {line_y} H150' stroke='{_BLUE}' stroke-width='2'/></g>")

    return (
        f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 {_WIDTH} {_HEIGHT}'>"
        "<g font-family='Courier New, monospace' font-size='30' font-weight='bold' text-anchor='middle'>"
        + digit(divisor, 34, 'dividend') + digit(tens, _TENS, 'dividend') + digit(ones, _ONES, 'dividend')
        + "<path d='M52 86 Q68 66 58 47 H150' fill='none' stroke='black' stroke-width='2'/>"
        + subtract('subtract1', 'product1', 127) + subtract('subtract2', 'product2', 209) + '</g>'
        + "<g id='finish'><polygon points='180,215 192,203 210,203 222,215 222,233 210,245 192,245 180,233' fill='#c62828'/>"
        "<text x='201' y='228' font-family='sans-serif' font-size='12' font-weight='bold' fill='white' text-anchor='middle'>STOP</text>"
        f"<text x='114' y='{_ROWS['answer']}' font-family='Courier New, monospace' font-size='21' font-weight='bold' fill='{_RED}' "
        f"text-anchor='end'>{dividend} ÷ {divisor} =</text></g></svg>")


def long_division(dividend, divisor, question_id):
    """Guided two-digit ÷ one-digit long division: two rounds of the four checklist questions.

    Only problems that follow that pattern are accepted: a two-digit answer, something left after
    the first round, and no remainder.
    """
    problem = f'{dividend} ÷ {divisor}'
    if not (10 <= dividend <= 99 and 2 <= divisor <= 9):
        raise ValueError(f'{problem}: use a two-digit number divided by 2 to 9.')
    tens, ones = divmod(dividend, 10)
    if tens < divisor:
        raise ValueError(f'{problem}: the answer must have two digits.')
    if dividend % divisor:
        raise ValueError(f'{problem}: there must be no remainder.')
    count1, left1 = divmod(tens, divisor)
    if not left1:
        raise ValueError(f'{problem}: something must be left after the first round.')
    product1 = divisor * count1
    part2 = left1 * 10 + ones
    count2 = part2 // divisor
    quotient = dividend // divisor

    options = [
        {'id': 'again', 'label': f'The {ones} again'},
        {'id': 'zero', 'label': 'A 0'},
        {'id': 'nothing', 'label': "Nothing. I'm done"},
    ]
    turn = quotient % 3  # so the correct button is not always in the same place
    options = options[turn:] + options[:turn]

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
                       _overlay('product2', _TENS, 2)),
        _left_input('left2', 'What is left at the end', part2, part2, _overlay('left2', _ONES)),
        {
            'id': 'bring2', 'label': 'What to bring down next', 'type': 'choice', 'options': options, 'answers': ['nothing'],
            'hints': [
                {'equals': 'again', 'code': 'REUSED_DIGIT', 'message': f'You already brought down the {ones}. Is there another digit after it in {dividend}?'},
                {'equals': 'zero', 'code': 'ADDED_ZERO', 'message': f'Only bring down digits that are in {dividend}.'},
            ],
            'default_hint': f'Look at {dividend}. Is there a digit you have not used?',
            'second_hint': f'{dividend} has two digits, {tens} and {ones}. You have used both of them. What is there to bring down?',
            'solution': f'You have used both digits of {dividend} and 0 is left, so you stop.',
        },
        _integer(
            'answer', 'Final answer', quotient, {'x': 121, 'y': _ROWS['answer'] - 27, 'width': 68, 'height': _BOX_HEIGHT},
            [(count2 * 10 + count1, 'REVERSED', 'Those are the right digits. Read the top number from left to right.'),
             (part2, 'WRONG_ROW', f'{part2} is part of your working. The answer is the number on top.')],
            'Look at the number you wrote on top. Read it from left to right.',
            f'The digits on top are {count1} and then {count2}. Put them together.',
            f'{problem} = {quotient}, with nothing left over.'),
    ]

    times, get, left, bring = DIVISION_CHECKLIST

    def step(input_id, ask, prompt=None, arrow=None, show=None):
        item = {'ask': ask, 'inputs': [input_id]}
        if prompt:
            item['prompt'] = prompt
        if arrow:
            item['arrow_from'] = {'x': arrow[0], 'y': arrow[1]}
        if show:
            item['show'] = [show]
        return item

    def beside(row):
        return 228, _ROWS[row] - 10

    steps = [
        step('times1', f'How many times does {divisor} go into {tens}?', times, beside('quotient')),
        step('product1', f'What do you get?\n{divisor} × {count1} = ?', get, beside('product1')),
        step('left1', f'How much is left?\n{tens} − {product1} = ?', left, beside('left1'), 'subtract1'),
        step('bring1', 'What do you bring next?', bring, (_ONES, _ROWS['dividend'] + 8)),
        step('times2', f'How many times does {divisor} go into {part2}?', times, beside('quotient')),
        step('product2', f'What do you get?\n{divisor} × {count2} = ?', get, beside('product2')),
        step('left2', f'How much is left?\n{part2} − {part2} = ?', left, beside('left2'), 'subtract2'),
        step('bring2', 'What do you bring next?', bring),
        step('answer', f'Now write your answer.\n{problem} = ?', None, beside('answer'), 'finish'),
    ]
    return {
        'id': question_id,
        'instruction': f'Use long division to solve {problem}.',
        'checklist': DIVISION_CHECKLIST,
        'visual': {
            'description': f'Long division: {dividend} divided by {divisor}. The answer goes on top and the working goes underneath.',
            'svg': _division_svg(dividend, divisor),
        },
        'content': ['{{bring2}}'],
        'steps': steps,
        'inputs': inputs,
    }


def long_division_document(problems, title):
    """A complete GP document from (dividend, divisor) pairs."""
    objective = 'Divide a two-digit number by a one-digit number using long division, with no remainder'
    questions = []
    for number, (dividend, divisor) in enumerate(problems, 1):
        question = long_division(dividend, divisor, f'Q{number:02d}')
        questions.append({'id': question.pop('id'), 'objective': objective, **question})
    return {'schema_version': '1.0', 'title': title, 'objectives': [objective], 'questions': questions}
