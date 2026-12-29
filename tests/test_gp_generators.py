import unittest

from gp.generators import long_division, long_division_document
from gp.grading import evaluate_try
from gp.validation import validate_document


def supported_problems():
    for divisor in range(2, 10):
        for dividend in range(10, 100):
            tens = dividend // 10
            if tens > divisor and tens % divisor:
                yield dividend, divisor


class LongDivisionGeneratorTests(unittest.TestCase):
    def test_every_supported_problem_is_valid_and_mathematically_right(self):
        problems = list(supported_problems())
        self.assertLessEqual({(72, 3), (77, 3), (40, 3)}, set(problems))  # exact, remainder, one-digit product
        for start in range(0, len(problems), 50):
            result = validate_document(long_division_document(problems[start:start + 50], 'T'))
            self.assertEqual((result.errors, result.warnings), ([], []))
        for dividend, divisor in problems:
            with self.subTest(dividend=dividend, divisor=divisor):
                question = long_division(dividend, divisor, 'Q01')
                keys = {i['id']: i['answers'][0] for i in question['inputs']}
                self.assertEqual(keys['times1'] * divisor, keys['product1'])
                self.assertEqual(dividend // 10 - keys['product1'], keys['left1'])
                self.assertLess(keys['left1'], divisor)
                self.assertEqual(keys['times2'] * divisor, keys['product2'])
                self.assertEqual(keys['left1'] * 10 + keys['bring1'] - keys['product2'], keys['left2'])
                self.assertLess(keys['left2'], divisor)
                self.assertEqual(keys['answer'], keys['times1'] * 10 + keys['times2'])
                self.assertEqual(keys['answer'] * divisor + keys['left2'], dividend)
                # The remainder is asked for only when there is one.
                self.assertEqual(keys.get('remainder', 0), keys['left2'])
                self.assertEqual(question['steps'][-1]['inputs'], ['answer', 'remainder'] if keys['left2'] else ['answer'])

    def test_hints_answer_the_mistake_that_was_made(self):
        inputs = {i['id']: i for i in long_division(72, 3, 'Q01')['inputs']}

        def hint(input_id, value, number=1):
            return evaluate_try(inputs[input_id], value, number)['hint']['message']
        self.assertEqual(hint('times1', '3'), '3 × 3 = 9, which is more than 7. Try a smaller number.')
        self.assertEqual(hint('times1', '1'), '3 × 1 = 3. You can fit in more 3s before you pass 7.')
        self.assertEqual(hint('times1', '3', 2), '3 × 2 = 6, and 3 × 3 = 9 is too big. So how many times does 3 go into 7?')
        self.assertEqual(hint('product1', '5'), 'It looks like you added. Multiply instead: 3 × 2.')
        self.assertEqual(hint('answer', '42'), 'Those are the right digits. Read the top number from left to right.')

    def test_problems_outside_the_pattern_are_refused(self):
        for dividend, divisor, reason in ((24, 3, 'two digits'), (84, 2, 'left after'), (144, 3, 'two-digit number')):
            with self.assertRaisesRegex(ValueError, reason):
                long_division(dividend, divisor, 'Q01')


if __name__ == '__main__':
    unittest.main()
