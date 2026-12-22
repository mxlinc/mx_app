const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '..', 'static', 'js', 'template-handlers.js'), 'utf8');
const context = vm.createContext({});
vm.runInContext(source + '\nglobalThis.MHSHandler = TemplateHandlerMHS;', context);

function handler(mode = 'all') {
    return new context.MHSHandler({}, {
        mode,
        hotspots: [
            {id: 'hotspot1', x: 0.1, y: 0.1, width: 0.2, height: 0.3},
            {id: 'hotspot2', x: 0.4, y: 0.1, width: 0.2, height: 0.3},
            {id: 'hotspot3', x: 0.7, y: 0.1, width: 0.2, height: 0.3},
        ],
        answer: {correct_hotspot_ids: ['hotspot1', 'hotspot3']},
    });
}

test('all mode needs exactly one point in every correct hotspot', async () => {
    const player = handler();
    const first = {x: 0.2, y: 0.2};
    const third = {x: 0.8, y: 0.2};
    assert.equal(await player.checkAsync([third, first]), true);
    for (const points of [[first], [first, third, first], [first, third, {x: 0.5, y: 0.2}], [first, {x: 0, y: 0}]]) {
        assert.equal(await player.checkAsync(points), false);
    }
});

test('single mode accepts any correct region and includes exact decimal edges', async () => {
    const player = handler('single');
    assert.equal(await player.checkAsync([{x: 0.9, y: 0.4}]), true);
    assert.equal(await player.checkAsync([{x: 0.5, y: 0.2}]), false);
    assert.equal(player.correctHotspots.length, 2);
});
