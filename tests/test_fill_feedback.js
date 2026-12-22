const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const vm = require('node:vm');

const jsDir = path.join(__dirname, '..', 'static', 'js');
const context = vm.createContext({document: {createElement: () => ({})}});
vm.runInContext(
    fs.readFileSync(path.join(jsDir, 'template-handlers.js'), 'utf8') +
    fs.readFileSync(path.join(jsDir, 'unified-question-component.js'), 'utf8') +
    '\nglobalThis.FillHandler = TemplateHandlerFILL;' +
    '\nglobalThis.Component = UnifiedQuestionComponent;',
    context
);

test('FILL shows the worked solution only when at least one blank is wrong', async () => {
    const question = {
        stem: {feedback: {html: 'Solution: <math>5</math>'}},
        input: {blanks: [{id: 'blank1'}, {id: 'blank2'}]},
        answer: {correct: [
            {response_type: 'numeric', accepted_numeric: [5]},
            {response_type: 'numeric', accepted_numeric: [3]},
        ]},
    };
    for (const [secondAnswer, expected] of [['4', false], ['3', true]]) {
        const shown = [];
        const container = {
            querySelectorAll: () => [],
            querySelector: () => null,
            appendChild: element => shown.push(element),
        };
        const component = new context.Component({question, container});
        component.handler = new context.FillHandler(container, question);
        component.handler.getAnswer = () => ({blank1: '5', blank2: secondAnswer});
        assert.equal(await component.submitAnswer(), expected);
        assert.equal(shown.length, expected ? 0 : 1);
        if (!expected) assert.equal(shown[0].innerHTML, question.stem.feedback.html);
    }
});
