const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {test} = require('node:test');

const source = fs.readFileSync(path.join(__dirname, '..', 'static', 'js', 'gp-renderer.js'), 'utf8');
const context = {};
vm.runInNewContext(source, {window: context});
const {sentenceLines, checklistProgress} = context.GPRenderer;

test('each sentence starts on a new line', () => {
    assert.equal(
        sentenceLines('Baker Ben wrote $\\frac23 = \\frac45$ on his card. The bars show that these are not equal. Find the numbers.'),
        'Baker Ben wrote $\\frac23 = \\frac45$ on his card.\nThe bars show that these are not equal.\nFind the numbers.');
});

test('decimals, math and lowercase continuations are left alone', () => {
    assert.equal(sentenceLines('0.6 = 6% is wrong. $3.5 + x$ is fine. e.g. this stays.'),
                 '0.6 = 6% is wrong.\n$3.5 + x$ is fine. e.g. this stays.');
    assert.equal(sentenceLines('Is $x = 2. Y$ true? Yes!'), 'Is $x = 2. Y$ true?\nYes!');
});

test('the guided checklist ticks finished prompts and restarts each round', () => {
    const steps = ['a', 'b', 'a', 'b', undefined].map(prompt => ({prompt}));
    const at = index => {
        const {done, current} = checklistProgress(['a', 'b'], steps, index);
        return [[...done], current];
    };
    assert.deepEqual([0, 1, 2, 3, 4, 5].map(at),
                     [[[], 0], [[0], 1], [[], 0], [[0], 1], [[0, 1], -1], [[0, 1], -1]]);
});
