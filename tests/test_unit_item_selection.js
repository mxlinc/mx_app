const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {test} = require('node:test');

const template = fs.readFileSync(path.join(__dirname, '..', 'templates', 'units_list.html'), 'utf8');
const script = template.match(/{% block scripts %}\s*<script>([\s\S]*?)<\/script>/)[1];

function fixture(items) {
    const elements = {
        'cu-sort-btn': {hidden: true, disabled: true},
        'cu-move-actions': {hidden: true},
        'cu-unit-actions': {hidden: true},
        'cu-select-all-wrap': {hidden: true},
        'cu-select-all': {checked: false, indeterminate: false},
        'cu-selected-count': {hidden: true, textContent: ''},
        'cu-move-before-btn': {disabled: false},
        'cu-move-after-btn': {disabled: false},
        'cu-unit-move-btn': {disabled: false},
        'cu-error': {style: {}, textContent: ''},
        'cu-status': {style: {}, textContent: ''},
        'cu-empty': {style: {}},
        'cu-unit-target': {
            value: '', selectedIndex: 0,
            options: [{textContent: 'Choose a unit…'}, {textContent: ' Fractions 2 '}],
        },
        'cu-move-target': {
            value: '',
            disabled: false,
            options: [],
            replaceChildren() { this.options = []; },
            appendChild(option) { this.options.push(option); },
        },
    };
    const list = {
        children: [],
        querySelectorAll() { return this.children.filter(row => row.dataset); },
        append(...rows) { this.children = rows; },
    };
    function node(properties = {}) {
        return {
            ...properties,
            replaceWith(replacement) {
                const index = list.children.indexOf(this);
                assert.notEqual(index, -1);
                list.children.splice(index, 1, replacement);
            },
            remove() {
                list.children.splice(list.children.indexOf(this), 1);
            },
        };
    }
    list.children = items.map(item => {
        const match = /^([VQI])-(\d+)$/.exec(item.code);
        const type = {V: 'video', Q: 'quiz', I: 'interaction'}[item.code[0]];
        const selectable = /^[VQI]-/.test(item.code);
        const dataset = {code: item.code};
        if (selectable) dataset.type = type;
        if (match) dataset.sortId = String(Number(match[2]));
        return node({
            dataset,
            checkbox: selectable ? {checked: Boolean(item.checked), disabled: false} : null,
            querySelector(selector) {
                if (!this.checkbox || this.checkbox.disabled) return null;
                if (selector.includes(':checked') && !this.checkbox.checked) return null;
                return this.checkbox;
            },
        });
    });
    const requests = [];
    const context = vm.createContext({
        document: {
            getElementById(id) {
                if (id === 'cu-item-list') return list;
                return elements[id] || {style: {}, addEventListener() {}};
            },
            createComment() { return node(); },
            createElement() { return {dataset: {}}; },
            querySelectorAll() { return list.querySelectorAll(); },
        },
        confirm() { return true; },
        fetch() { throw new Error('Local reordering must not send a request'); },
    });
    vm.runInContext(script, context);
    const codes = () => list.children.map(row => row.dataset.code);
    return {context, list, elements, requests, codes};
}

test('sorts each selected type numerically within its own slots', () => {
    const {context, list, codes} = fixture([
        {code: 'V-30', checked: true}, {code: 'Q-20', checked: true}, {code: 'I-9'},
        {code: 'V-10', checked: true}, {code: 'Q-5', checked: true}, {code: 'unknown'},
        {code: 'V-2', checked: true},
    ]);
    const original = [...list.children];
    context.sortSelectedItems();
    assert.deepEqual(codes(), ['V-2', 'Q-5', 'I-9', 'V-10', 'Q-20', 'unknown', 'V-30']);
    assert.equal(list.children[2], original[2]);
    assert.equal(list.children[5], original[5]);
    assert.ok(context.selectedItemRows().every(row => row.checkbox.checked));
});

test('sorts only selected quizzes, leaving unselected items in place', () => {
    const {context, codes} = fixture([
        {code: 'V-0001'}, {code: 'Q-30', checked: true}, {code: 'Q-20'},
        {code: 'I-0001'}, {code: 'Q-10', checked: true}, {code: 'Q-2', checked: true},
    ]);
    context.sortSelectedItems();
    assert.deepEqual(codes(), ['V-0001', 'Q-2', 'Q-20', 'I-0001', 'Q-10', 'Q-30']);
});

test('a type with a single selection or a non-numeric code is not reordered', () => {
    const {context, codes} = fixture([
        {code: 'V-abc', checked: true}, {code: 'Q-30', checked: true},
        {code: 'V-5', checked: true}, {code: 'Q-10', checked: true},
    ]);
    context.sortSelectedItems();
    assert.deepEqual(codes(), ['V-abc', 'Q-10', 'V-5', 'Q-30']);

    const single = fixture([{code: 'V-9', checked: true}, {code: 'Q-2', checked: true}, {code: 'V-1'}]);
    const original = [...single.list.children];
    single.context.updateSelectionControls();
    assert.equal(single.elements['cu-sort-btn'].hidden, false);
    assert.equal(single.elements['cu-sort-btn'].disabled, true);
    single.context.sortSelectedItems();
    assert.deepEqual(single.list.children, original);
});

test('equal numeric suffixes retain their relative order', () => {
    const {context, list} = fixture([
        {code: 'Q-010', checked: true}, {code: 'Q-10', checked: true},
        {code: 'V-1'}, {code: 'Q-2', checked: true},
    ]);
    const original = [...list.children];
    context.sortSelectedItems();
    assert.deepEqual(list.children, [original[3], original[0], original[2], original[1]]);
});

test('controls reflect selection and select-all toggles every selectable item', () => {
    const {context, list, elements} = fixture([{code: 'V-1'}, {code: 'Q-2'}, {code: 'odd'}]);
    context.updateSelectionControls();
    assert.equal(elements['cu-select-all-wrap'].hidden, false);
    assert.equal(elements['cu-sort-btn'].hidden, true);
    assert.equal(elements['cu-unit-actions'].hidden, true);
    assert.equal(elements['cu-selected-count'].hidden, true);

    list.children[0].checkbox.checked = true;
    context.updateSelectionControls();
    assert.equal(elements['cu-select-all'].indeterminate, true);
    assert.equal(elements['cu-unit-actions'].hidden, false);
    assert.equal(elements['cu-selected-count'].textContent, '1 selected');

    context.toggleSelectAll(true);
    assert.equal(context.selectedItemRows().length, 2);
    assert.equal(elements['cu-select-all'].checked, true);
    assert.equal(list.children[2].checkbox, null);

    context.toggleSelectAll(false);
    assert.equal(context.selectedItemRows().length, 0);
    assert.equal(elements['cu-sort-btn'].hidden, true);
});

test('removing a selected item updates the controls', () => {
    const {context, list, elements} = fixture([
        {code: 'V-10', checked: true}, {code: 'V-2', checked: true},
    ]);
    context.updateSelectionControls();
    assert.equal(elements['cu-sort-btn'].disabled, false);
    const first = list.children[0];
    context.removeItem({closest() { return first; }});
    assert.equal(elements['cu-sort-btn'].disabled, true);
    const last = list.children[0];
    context.removeItem({closest() { return last; }});
    assert.equal(elements['cu-sort-btn'].hidden, true);
});

test('validates item codes and handles padding numerically', () => {
    const {context} = fixture([]);
    for (const [code, expected] of [['Q-0002', 2], ['V-10', 10], ['I-0', 0]]) {
        assert.equal(context.itemSortId(code), expected);
    }
    for (const code of ['Q-bad', 'V-', 'I-1x', 'Q--1', 'Q-1.5', 'X-2', 'Q-9007199254740992']) {
        assert.equal(context.itemSortId(code), null);
    }
});

test('moves mixed selected items together before an unselected item', () => {
    const {context, codes, elements} = fixture([
        {code: 'Q-1'}, {code: 'V-30', checked: true}, {code: 'I-1', checked: true},
        {code: 'Q-10', checked: true}, {code: 'V-2'},
    ]);
    context.updateSelectionControls();
    elements['cu-move-target'].value = '0';
    context.moveSelectedItems('before');
    assert.deepEqual(codes(), ['V-30', 'I-1', 'Q-10', 'Q-1', 'V-2']);
});

test('moves selected items after an unselected destination item', () => {
    const {context, codes, elements} = fixture([
        {code: 'V-30', checked: true}, {code: 'Q-1'}, {code: 'I-10', checked: true},
        {code: 'Q-2'}, {code: 'V-2'},
    ]);
    context.updateSelectionControls();
    elements['cu-move-target'].value = '1';
    context.moveSelectedItems('after');
    assert.deepEqual(codes(), ['Q-1', 'Q-2', 'V-30', 'I-10', 'V-2']);
});

test('reposition controls list only unselected items and disable when none exist', () => {
    const {context, elements} = fixture([{code: 'Q-10', checked: true}, {code: 'V-1'}, {code: 'Q-2'}]);
    context.updateSelectionControls();
    assert.equal(elements['cu-move-actions'].hidden, false);
    assert.deepEqual(elements['cu-move-target'].options.map(option => option.dataset.code), ['V-1', 'Q-2']);

    const all = fixture([{code: 'Q-10', checked: true}, {code: 'V-2', checked: true}]);
    all.context.updateSelectionControls();
    assert.equal(all.elements['cu-move-target'].disabled, true);
    assert.equal(all.elements['cu-move-before-btn'].disabled, true);
    assert.equal(all.elements['cu-move-after-btn'].disabled, true);
});

test('move to unit posts selection plus current order and removes moved rows', async () => {
    const {context, codes, elements} = fixture([
        {code: 'V-1', checked: true}, {code: 'Q-2'}, {code: 'I-3', checked: true}, {code: 'Q-4'},
    ]);
    let request;
    context.fetch = (url, options) => {
        request = {url, body: JSON.parse(options.body)};
        return Promise.resolve({json: () => ({ok: true, moved: ['V-1'], skipped: ['I-3']})});
    };
    vm.runInContext('currentAuId = 7', context);
    elements['cu-unit-target'].value = '12';
    elements['cu-unit-target'].selectedIndex = 1;
    await context.moveSelectedToUnit();
    assert.equal(request.url, '/units/7/move-items');
    assert.deepEqual(request.body, {
        target_au_id: 12, codes: ['V-1', 'I-3'], source_codes: ['V-1', 'Q-2', 'I-3', 'Q-4'],
    });
    assert.deepEqual(codes(), ['Q-2', 'Q-4']);
    assert.match(elements['cu-status'].textContent, /Moved 1 item to "Fractions 2"\..*I-3/);
    assert.equal(elements['cu-unit-move-btn'].disabled, false);
    assert.equal(vm.runInContext('unitsChanged', context), true);
});

test('move to unit requires a target and keeps rows on failure', async () => {
    const {context, codes, elements} = fixture([{code: 'V-1', checked: true}, {code: 'Q-2'}]);
    context.moveSelectedToUnit();
    assert.match(elements['cu-error'].textContent, /Choose a unit/);

    context.fetch = () => Promise.resolve({json: () => ({ok: false, error: 'Target unit not found'})});
    elements['cu-unit-target'].value = '99';
    elements['cu-unit-target'].selectedIndex = 1;
    await context.moveSelectedToUnit();
    assert.deepEqual(codes(), ['V-1', 'Q-2']);
    assert.equal(elements['cu-error'].textContent, 'Target unit not found');
});
