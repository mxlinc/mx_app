const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {test} = require('node:test');

const template = fs.readFileSync(path.join(__dirname, '..', 'templates', 'unit_finetune.html'), 'utf8');
const script = template.match(/<script>\s*(\/\/ ── Constants[\s\S]*?)<\/script>/)[1];

function fixture(fetchImpl) {
  const elements = {};
  const requests = [];
  const scrolls = [];
  const document = {
    getElementById(id) {
      if (!elements[id]) {
        elements[id] = {
          style: {}, dataset: {}, hidden: true,
          classList: {toggle() {}, add() {}, remove() {}},
          addEventListener(type, handler) { this[type] = handler; },
          setAttribute() {},
        };
      }
      return elements[id];
    },
    querySelectorAll() { return []; },
  };
  const workArea = document.getElementById('work-area');
  workArea.querySelectorAll = () => [];
  document.getElementById('student-sel').value = '42';
  const context = vm.createContext({
    document,
    window: {scrollX: 2, scrollY: 400, scrollTo: (...args) => scrolls.push(args)},
    setTimeout() { return 1; },
    clearTimeout() {},
    alert(message) { throw new Error(`Unexpected alert: ${message}`); },
    confirm() { throw new Error('Unexpected confirmation'); },
    async fetch(url, options = {}) {
      const request = {url, body: options.body ? JSON.parse(options.body) : null};
      requests.push(request);
      return {async json() { return fetchImpl(request); }};
    },
  });
  vm.runInContext(script, context);
  return {context, document, elements, requests, scrolls};
}

function preview(items) {
  return {
    ok: true, student_id: 42, au_id: 7, au_name: 'Fractions', items,
    summary: {move: 0, create: 0, choose_source: 0},
  };
}

test('sync adds missing items without a review and refreshes the work area', async () => {
  const {context, elements, requests, scrolls} = fixture(({url}) => {
    if (url.endsWith('sync-unit-preview')) return preview([
      {action: 'already_in_target', item_code: 'Q-1'},
      {action: 'create', item_code: 'Q-2'},
    ]);
    if (url.endsWith('sync-unit-commit')) return {ok: true, message: 'Added 1 new item as Future.'};
    return {ok: true, units: [], parked_units: []};
  });
  const button = {dataset: {auId: '7'}};
  await context.syncUnit({stopPropagation() {}}, button);
  assert.deepEqual(requests.map(request => request.url), [
    '/unit/api/sync-unit-preview', '/unit/api/sync-unit-commit',
    '/unit/api/finetune-work?student_id=42',
  ]);
  assert.deepEqual(requests[1].body, {
    student_id: 42, au_id: 7, move_row_ids: [], create_codes: ['Q-2'], activate_parked: false,
  });
  assert.equal(elements['sync-modal'], undefined);
  assert.match(elements['work-notice'].textContent, /Future/);
  assert.deepEqual(scrolls, [[2, 400]]);
  assert.equal(button.disabled, false);
});

test('activation without moves is committed without review', async () => {
  const {context, requests} = fixture(({url}) => {
    if (url.endsWith('sync-unit-preview')) return preview([{action: 'create', item_code: 'V-1'}]);
    if (url.endsWith('sync-unit-commit')) return {ok: true, message: 'Activated.'};
    return {ok: true, units: [], parked_units: []};
  });
  await context.activateParked(7, {});
  assert.equal(requests[1].body.activate_parked, true);
  assert.deepEqual(requests[1].body.create_codes, ['V-1']);
});

test('moves and ambiguous sources still require review', async () => {
  for (const action of ['move', 'choose_source']) {
    const source = {id: 3, au_name: 'Other', status: 'done'};
    const {context, elements, requests} = fixture(() => preview([{
      action, item_code: 'Q-1', display_name: 'Quiz', source_rows: [source],
    }]));
    await context.syncUnit({stopPropagation() {}}, {dataset: {auId: '7'}});
    assert.equal(requests.length, 1);
    assert.equal(elements['sync-modal'].style.display, 'block');
  }
});

test('reviewed moves are submitted only after confirmation', async () => {
  const {context, document, elements, requests} = fixture(({url}) => {
    if (url.endsWith('sync-unit-preview')) return preview([{
      action: 'move', item_code: 'Q-1', display_name: 'Quiz',
      source_rows: [{id: 3, au_name: 'Other', status: 'done'}],
    }]);
    if (url.endsWith('sync-unit-commit')) return {ok: true, message: 'Moved 1 item.'};
    return {ok: true, units: [], parked_units: []};
  });
  document.querySelectorAll = selector => selector.startsWith('.sync-move') ? [{value: '3'}] : [];
  await context.syncUnit({stopPropagation() {}}, {dataset: {auId: '7'}});
  await context.commitSyncPreview();
  assert.deepEqual(requests[1].body.move_row_ids, [3]);
  assert.equal(elements['sync-modal'].style.display, 'none');
  assert.equal(elements['work-notice'].textContent, 'Moved 1 item.');
});

test('parking does not prompt and warns that assigned items stay visible', async () => {
  const {context, elements, requests} = fixture(({url}) => {
    if (url.endsWith('/park')) return {ok: true};
    return {ok: true, units: [], parked_units: []};
  });
  const button = {dataset: {auId: '7'}};
  await context.parkUnit({stopPropagation() {}}, button);
  assert.deepEqual(requests[0].body, {student_id: 42, unit_id: 7});
  assert.match(elements['work-notice'].textContent, /Assigned items remain/);
});

test('an old work-list response cannot overwrite a newly selected student', async () => {
  let resolveFirst;
  const first = new Promise(resolve => { resolveFirst = resolve; });
  const {context, elements} = fixture(({url}) => {
    if (url.includes('student_id=42')) return first;
    return {ok: true, units: [], parked_units: []};
  });
  const oldLoad = context.loadWorkList(42);
  elements['student-sel'].value = '43';
  await context.loadWorkList(43);
  resolveFirst({ok: false, error: 'Old student response'});
  await oldLoad;
  assert.match(elements['work-area'].innerHTML, /No work assigned/);
});

test('a late preview cannot sync a previously selected student', async () => {
  let resolvePreview;
  const pending = new Promise(resolve => { resolvePreview = resolve; });
  const {context, elements, requests} = fixture(() => pending);
  const sync = context.syncUnit({stopPropagation() {}}, {dataset: {auId: '7'}});
  elements['student-sel'].value = '43';
  resolvePreview(preview([{action: 'create', item_code: 'Q-1'}]));
  await sync;
  assert.equal(requests.length, 1);
});

test('refresh preserves open and collapsed units and opens newly activated units', async () => {
  const {context, elements, scrolls} = fixture(() => ({ok: true, units: [], parked_units: []}));
  const sections = ['id:7', 'id:8', 'id:9'].map(key => {
    const body = {style: {display: 'none'}};
    const section = {
      dataset: {unitKey: key}, body,
      classList: {toggle(name, value) { section.collapsed = value; }},
      querySelector(selector) {
        if (selector === '.unit-body') return body;
        return {closest() { return section; }};
      },
    };
    return section;
  });
  let allQueries = 0;
  elements['work-area'].querySelectorAll = selector => {
    if (selector === '.unit-section:not(.is-collapsed)') return [{dataset: {unitKey: 'id:7'}}];
    if (selector === '.unit-section') {
      allQueries++;
      return allQueries === 1 ? sections.slice(0, 2) : sections;
    }
    return [];
  };
  await context.loadWorkList(42, true);
  assert.equal(sections[0].body.style.display, '');
  assert.equal(sections[1].body.style.display, 'none');
  assert.equal(sections[2].body.style.display, '');
  assert.deepEqual(scrolls, [[2, 400]]);
});

test('active units start collapsed and count only future quizzes', () => {
  const {context, elements} = fixture(() => ({}));
  context.renderWorkArea({units: [{
    au_id: 7, au_name: 'Fractions', items: [
      {id: 1, item_code: 'Q-1', type: 'quiz', status: 'future'},
      {id: 2, item_code: 'Q-2', type: 'quiz', status: 'done'},
      {id: 3, item_code: 'V-1', type: 'video', status: 'future'},
      {id: 4, item_code: 'GP-1', type: 'gp', status: 'future'},
    ],
  }], parked_units: []});
  const html = elements['work-area'].innerHTML;
  assert.match(html, /class="unit-section is-collapsed"/);
  assert.match(html, /class="unit-body" style="display:none"/);
  assert.match(html, /class="future-quiz-count"[^>]*>1 Future<\/span>/);
});

test('changing quiz status updates the future count without including other items', async () => {
  const {context, document} = fixture(() => ({ok: true}));
  const badge = {};
  const rows = [
    {dataset: {status: 'future', itemType: 'quiz'}},
    {dataset: {status: 'assigned', itemType: 'quiz'}},
    {dataset: {status: 'future', itemType: 'video'}},
  ];
  const section = {
    querySelector(selector) { return selector === '.future-quiz-count' ? badge : null; },
    querySelectorAll() { return rows.filter(row => row.dataset.itemType === 'quiz' && row.dataset.status === 'future'); },
  };
  rows[0].closest = () => section;
  rows[0].querySelector = () => null;
  document.querySelector = () => rows[0];
  await context.setStatus(1, 'assigned', {});
  assert.equal(badge.textContent, '0 Future');
  await context.setStatus(1, 'future', {});
  assert.equal(badge.textContent, '1 Future');
});

test('refresh failure keeps the old work visible and reports the error', async () => {
  const {context, elements} = fixture(() => ({ok: false, error: 'Unavailable'}));
  elements['work-area'].innerHTML = 'Existing work';
  assert.equal(await context.loadWorkList(42, true), false);
  assert.equal(elements['work-area'].innerHTML, 'Existing work');
  assert.match(elements['work-notice'].textContent, /Change saved, but refresh failed: Unavailable/);
});

test('a rejected automatic sync reports the server error without a refresh', async () => {
  const {context, elements, requests} = fixture(({url}) => {
    if (url.endsWith('sync-unit-preview')) return preview([{action: 'create', item_code: 'Q-1'}]);
    return {ok: false, error: 'The item is no longer eligible.'};
  });
  await context.syncUnit({stopPropagation() {}}, {dataset: {auId: '7'}});
  assert.equal(requests.length, 2);
  assert.match(elements['work-notice'].textContent, /no longer eligible/);
});

test('parked units appear above work in a four-column grid with click-to-activate', () => {
  const {context, elements} = fixture(() => ({}));
  assert.ok(template.indexOf('id="parked-area"') < template.indexOf('id="work-area"'));
  assert.match(template, /grid-template-columns:repeat\(4, minmax\(0, 1fr\)\)/);
  context.renderWorkArea({
    units: [],
    parked_units: [{unit_id: 7, au_name: 'Fractions', is_hidden: false}],
  });
  const html = elements['parked-area'].innerHTML;
  assert.match(html, /onclick="activateParked\(7, this\)"/);
  assert.match(html, /onclick="setParkedVisibility\(7, true, this\)"/);
  assert.doesNotMatch(html, />Activate<\/button>/);
});

test('visible and hidden parked units show accessible quiz progress', () => {
  const {context, elements} = fixture(() => ({}));
  context.renderWorkArea({units: [], parked_units: [
    {unit_id: 7, au_name: 'Fractions', is_hidden: false, quiz_done_count: 2, quiz_total_count: 10},
    {unit_id: 8, au_name: 'Decimals', is_hidden: true, quiz_done_count: 0, quiz_total_count: 3},
  ]});
  assert.match(elements['parked-area'].innerHTML, /\[2\/10\]/);
  assert.match(elements['parked-area'].innerHTML, /2 of 10 quizzes done/);
  context.toggleHiddenParked();
  assert.match(elements['parked-area'].innerHTML, /\[0\/3\]/);
  assert.match(elements['parked-area'].innerHTML, /0 of 3 quizzes done/);
});

test('Show All temporarily reveals hidden units and restores only the selected unit', async () => {
  const parked = [
    {unit_id: 7, au_name: 'First', is_hidden: true},
    {unit_id: 8, au_name: 'Second', is_hidden: true},
    {unit_id: 9, au_name: 'Visible', is_hidden: false},
  ];
  const {context, elements, requests} = fixture(({url, body}) => {
    if (url.endsWith('parked-visibility')) {
      parked.find(unit => unit.unit_id === body.unit_id).is_hidden = body.hidden;
      return {ok: true};
    }
    return {ok: true, units: [], parked_units: parked};
  });
  await context.loadWorkList(42);
  assert.doesNotMatch(elements['parked-area'].innerHTML, />First/);
  assert.match(elements['parked-area'].innerHTML, /Show All \(2\)/);
  context.toggleHiddenParked();
  assert.match(elements['parked-area'].innerHTML, /onclick="setParkedVisibility\(7, false, this\)"/);
  assert.match(elements['parked-area'].innerHTML, /onclick="activateParked\(9, this\)"/);
  await context.setParkedVisibility(7, false, {});
  assert.deepEqual(requests[1].body, {student_id: 42, unit_id: 7, hidden: false});
  context.toggleHiddenParked();
  assert.match(elements['parked-area'].innerHTML, /onclick="activateParked\(7, this\)"/);
  assert.doesNotMatch(elements['parked-area'].innerHTML, />Second/);
  assert.match(elements['parked-area'].innerHTML, /Show All \(1\)/);
});

test('hiding a parked unit sends a visibility update without activation', async () => {
  const {context, requests} = fixture(({url}) => url.endsWith('parked-visibility')
    ? {ok: true} : {ok: true, units: [], parked_units: []});
  await context.setParkedVisibility(7, true, {});
  assert.deepEqual(requests[0], {
    url: '/unit/api/parked-visibility', body: {student_id: 42, unit_id: 7, hidden: true},
  });
  assert.equal(requests.length, 2);
});

test('hiding a visible unit in Show All removes it until Show All is reopened', async () => {
  const parked = [
    {unit_id: 7, au_name: 'Visible', is_hidden: false},
    {unit_id: 8, au_name: 'Hidden', is_hidden: true},
  ];
  const {context, elements} = fixture(({url, body}) => {
    if (url.endsWith('parked-visibility')) {
      parked.find(unit => unit.unit_id === body.unit_id).is_hidden = body.hidden;
      return {ok: true};
    }
    return {ok: true, units: [], parked_units: parked};
  });
  await context.loadWorkList(42);
  context.toggleHiddenParked();
  await context.setParkedVisibility(7, true, {});
  assert.doesNotMatch(elements['parked-area'].innerHTML, />Visible/);
  context.toggleHiddenParked();
  context.toggleHiddenParked();
  assert.match(elements['parked-area'].innerHTML, /Restore Visible to parked units/);
});

test('Collapse All closes only expanded units', () => {
  const {context, elements} = fixture(() => ({}));
  const bodies = [{style: {}}, {style: {}}];
  const sections = bodies.map(body => ({
    classList: {toggle(name, value) { assert.equal(value, true); }},
    querySelector() { return body; },
  }));
  elements['work-area'].querySelectorAll = selector => {
    assert.equal(selector, '.unit-section:not(.is-collapsed) .unit-header');
    return sections.map(section => ({closest() { return section; }}));
  };
  context.collapseAllUnits();
  assert.deepEqual(bodies.map(body => body.style.display), ['none', 'none']);
});
