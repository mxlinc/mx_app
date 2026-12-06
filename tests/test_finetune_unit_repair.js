const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {test} = require('node:test');

const template = fs.readFileSync(path.join(__dirname, '..', 'templates', 'unit_finetune.html'), 'utf8');
const script = template.match(/<script>\s*(\/\/ ── Constants[\s\S]*?)<\/script>/)[1];

function fixture(items) {
  const elements = {};
  const requests = [];
  const document = {
    getElementById(id) {
      if (!elements[id]) elements[id] = {style: {}, addEventListener() {}};
      return elements[id];
    },
    querySelectorAll() { return []; },
    querySelector(selector) {
      const name = selector.match(/name="([^"]+)"/)[1];
      const html = elements['repair-modal-items'].innerHTML;
      const inputs = [...html.matchAll(/<input type="radio" name="([^"]+)" value="([^"]+)"( checked)?>/g)];
      const input = inputs.find(match => match[1] === name && match[3]);
      return input ? {value: input[2]} : null;
    },
  };
  document.getElementById('student-sel').value = '42';
  const context = vm.createContext({
    document,
    alert() {},
    async fetch(url, options) {
      requests.push({url, body: JSON.parse(options.body)});
      return {async json() { return {ok: true, relinked: [{row_id: 1}]}; }};
    },
  });
  vm.runInContext(script, context);
  context.items = items;
  vm.runInContext('repairItems = items; loadWorkList = async () => {};', context);
  return {context, elements, requests};
}

test('preselects sole candidates and submits them while leaving unresolved items unchanged', async () => {
  const {context, elements, requests} = fixture([
    {row_id: 1, item_code: 'V-1', stored_unit_name: 'Old', candidates: [{au_id: 7, au_name: 'New'}]},
    {row_id: 2, item_code: 'Q-2', stored_unit_name: 'Old', candidates: []},
  ]);
  context.openRepairModal();
  assert.match(elements['repair-modal-items'].innerHTML, /name="repair-row-1" value="7" checked/);
  assert.match(elements['repair-modal-items'].innerHTML, /No current unit contains this item/);
  await context.commitRepairs();
  assert.equal(requests.length, 1);
  assert.equal(requests[0].url, '/unit/api/repair-unit-membership');
  assert.deepEqual(requests[0].body, {student_id: 42, repairs: [{row_id: 1, target_au_id: 7}]});
});

test('multiple candidates still require a choice even when other items are preselected', async () => {
  const {context, elements, requests} = fixture([
    {row_id: 1, item_code: 'V-1', stored_unit_name: 'Old', candidates: [{au_id: 7, au_name: 'New'}]},
    {row_id: 2, item_code: 'Q-2', stored_unit_name: 'Old', candidates: [
      {au_id: 8, au_name: 'First'}, {au_id: 9, au_name: 'Second'},
    ]},
  ]);
  context.openRepairModal();
  assert.doesNotMatch(elements['repair-modal-items'].innerHTML, /name="repair-row-2" value="\d+" checked/);
  await context.commitRepairs();
  assert.equal(requests.length, 0);
  assert.equal(elements['repair-modal-error'].textContent, 'Select one current unit for every repairable item.');
});
