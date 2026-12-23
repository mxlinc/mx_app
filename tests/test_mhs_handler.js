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

function selectable(mode = 'all', width = 800, height = 400) {
    const player = handler(mode);
    player.ready = true;
    player.svg = {getBoundingClientRect: () => ({width, height})};
    player.container = {querySelector: () => ({textContent: ''})};
    player.draw = () => {};
    return player;
}

test('clicking a marker toggles it off in both selection modes', () => {
    for (const mode of ['single', 'all']) {
        const player = selectable(mode);
        player.select({x: 0.2, y: 0.2});
        player.select({x: 0.21, y: 0.21});
        assert.equal(player.getAnswer(), null);
        player.select({x: 0.2, y: 0.2});
        player.select({x: 0.8, y: 0.2});
        assert.equal(player.points.length, mode === 'single' ? 1 : 2);
    }
});

test('marker hit area uses displayed pixels on wide and tall images', () => {
    for (const [width, height] of [[800, 200], [200, 800]]) {
        const player = selectable('all', width, height);
        player.select({x: 0.5, y: 0.5});
        player.select({x: 0.5 + 15 / width, y: 0.5});
        assert.equal(player.points.length, 0);
        player.select({x: 0.5, y: 0.5});
        player.select({x: 0.5, y: 0.5 + 17 / height});
        assert.equal(player.points.length, 2);
    }
});

test('image and overlay geometry use the displayed image box', () => {
    const player = selectable();
    player.image = {getBoundingClientRect: () => ({width: 640, height: 288})};
    player.svg = {getBoundingClientRect: () => ({width: 640, height: 288})};
    const bounds = player.image.getBoundingClientRect();
    assert.equal(bounds.width, 640);
    assert.equal(bounds.height, 288);
});

test('five-selection limit still allows removal, and locked or unloaded images ignore clicks', () => {
    const player = selectable();
    for (let index = 0; index < 6; index++) player.select({x: index / 10, y: 0.5});
    assert.equal(player.points.length, 5);
    player.select({x: 0.2, y: 0.5});
    assert.equal(player.points.length, 4);
    player.locked = true;
    player.select({x: 0.1, y: 0.5});
    assert.equal(player.points.length, 4);
    player.locked = false;
    player.ready = false;
    player.select({x: 0.1, y: 0.5});
    assert.equal(player.points.length, 4);
});

test('focus changes update only the keyboard cursor, preserving clickable markers', () => {
    const player = handler();
    const listeners = {};
    const svg = {
        addEventListener: (type, listener) => { listeners[type] = listener; },
        matches: () => true,
    };
    const image = {addEventListener: () => {}, complete: false};
    player.container = {
        addEventListener: () => {},
        querySelector: selector => selector === '.mhs-overlay' ? svg
            : selector === '.mhs-image' ? image : {textContent: ''},
    };
    let markerDraws = 0;
    let cursorDraws = 0;
    player.draw = () => { markerDraws++; };
    player.drawCursor = () => { cursorDraws++; };
    player.attachListeners();
    assert.equal(markerDraws, 1);
    listeners.focus();
    assert.equal(player.keyboardCursor, true);
    listeners.blur();
    assert.equal(player.keyboardCursor, false);
    assert.equal(markerDraws, 1);
    assert.equal(cursorDraws, 2);
});
