/* GP editor: one card per question (JSON + live preview), header card, reorder, save and publish. */
(function () {
  'use strict';

  const CODE = window.GP_EDITOR.code;
  const NEW_DOC_KEY = 'gp-new-document';
  const HEADER_KEYS = ['schema_version', 'title', 'objectives'];

  const els = {
    status: document.getElementById('gpe-status'),
    message: document.getElementById('gpe-message'),
    headerCard: document.getElementById('gpe-header-card'),
    cards: document.getElementById('gpe-cards'),
    add: document.getElementById('gpe-add'),
    validate: document.getElementById('gpe-validate'),
    save: document.getElementById('gpe-save'),
    publish: document.getElementById('gpe-publish'),
    discard: document.getElementById('gpe-discard'),
    fullToggle: document.getElementById('gpe-full-toggle'),
    full: document.getElementById('gpe-full'),
    fullEditor: document.getElementById('gpe-full-editor'),
    fullApply: document.getElementById('gpe-full-apply'),
  };

  let info = { code: CODE, status: 'new', version: null };
  let dirty = false;
  let header = null;          // {cm, issues}
  let cards = [];             // [{root, cm, preview, issues, title}]
  let fullCm = null;

  // ── Helpers ─────────────────────────────────────────────────────────────

  function el(tag, attrs, children) {
    const node = document.createElement(tag);
    Object.entries(attrs || {}).forEach(([k, v]) => {
      if (k === 'class') node.className = v;
      else if (k === 'text') node.textContent = v;
      else node.setAttribute(k, v);
    });
    (children || []).forEach(c => node.appendChild(typeof c === 'string' ? document.createTextNode(c) : c));
    return node;
  }

  function pretty(value) { return JSON.stringify(value, null, 2); }

  function showMessage(kind, text) {
    if (!text) { els.message.hidden = true; return; }
    els.message.hidden = false;
    els.message.dataset.kind = kind;
    els.message.textContent = text;
  }

  function setDirty(value) {
    dirty = value;
    renderStatus();
  }

  function renderStatus() {
    const labels = {
      new: 'New GP (not saved)',
      draft: 'Draft (never published)',
      published: `Published v${info.version}`,
      published_with_draft: `Published v${info.version} · draft changes saved`,
    };
    els.status.innerHTML = '';
    if (info.code) els.status.appendChild(el('strong', { text: info.code + ' ' }));
    els.status.appendChild(document.createTextNode(labels[info.status] || info.status));
    if (dirty) els.status.appendChild(el('span', { class: 'gpe-dirty', text: ' · unsaved edits' }));
    els.publish.hidden = !info.code;
    els.discard.hidden = info.status !== 'published_with_draft';
  }

  async function api(url, body) {
    const response = await fetch(url, {
      method: body === undefined ? 'GET' : 'POST',
      headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    let data = {};
    try { data = await response.json(); } catch (e) { data = { ok: false, error: `Server error (${response.status}).` }; }
    data.httpStatus = response.status;
    return data;
  }

  function makeEditor(host, value, onChange) {
    const cm = CodeMirror(host, {
      value: value, mode: { name: 'javascript', json: true }, lineNumbers: true,
      matchBrackets: true, autoCloseBrackets: true, tabSize: 2, indentUnit: 2, lineWrapping: true,
      viewportMargin: Infinity,
    });
    cm.on('change', () => { setDirty(true); if (onChange) onChange(); });
    return cm;
  }

  // ── Cards ───────────────────────────────────────────────────────────────

  function buildHeader(doc) {
    els.headerCard.innerHTML = '';
    const value = {};
    HEADER_KEYS.forEach(k => { if (doc[k] !== undefined) value[k] = doc[k]; });
    const code = el('div', { class: 'gpe-code' });
    const issues = el('ul', { class: 'gpe-issues' });
    const card = el('section', { class: 'gpe-card gpe-card-header' }, [
      el('div', { class: 'gpe-card-head' }, [el('span', { class: 'gpe-card-title', text: 'Document: title, schema version, objectives' })]),
      el('div', { class: 'gpe-card-body' }, [code]),
      issues,
    ]);
    els.headerCard.appendChild(card);
    header = { cm: makeEditor(code, pretty(value)), issues: issues };
  }

  function addCard(question) {
    const title = el('span', { class: 'gpe-card-title' });
    const code = el('div', { class: 'gpe-code' });
    const preview = el('div', { class: 'gpe-preview' }, [el('p', { class: 'gpe-preview-empty', text: 'Apply to preview.' })]);
    const issues = el('ul', { class: 'gpe-issues' });
    const applyBtn = el('button', { class: 'gpe-btn', type: 'button', text: 'Apply' });
    const deleteBtn = el('button', { class: 'gpe-btn gpe-btn-danger', type: 'button', text: 'Delete' });
    const root = el('section', { class: 'gpe-card' }, [
      el('div', { class: 'gpe-card-head' }, [el('span', { class: 'gpe-handle', title: 'Drag to reorder', text: '⠿' }), title, applyBtn, deleteBtn]),
      el('div', { class: 'gpe-card-body' }, [code, preview]),
      issues,
    ]);
    const card = { root: root, preview: preview, issues: issues, title: title };
    root._card = card;
    els.cards.appendChild(root);  // CodeMirror must be created on an attached element
    cards.push(card);
    card.cm = makeEditor(code, pretty(question), () => updateTitle(card));
    applyBtn.addEventListener('click', () => validateAndPreview(card));
    deleteBtn.addEventListener('click', () => {
      if (!confirm('Delete this question?')) return;
      cards = cards.filter(c => c !== card);
      root.remove();
      setDirty(true);
      renumber();
    });
    updateTitle(card);
    return card;
  }

  function updateTitle(card) {
    const position = cards.indexOf(card) + 1;
    let id = '';
    try { id = JSON.parse(card.cm.getValue()).id || ''; } catch (e) { id = '(invalid JSON)'; }
    card.title.textContent = `Question ${position || cards.length}${id ? ' · ' + id : ''}`;
  }

  function renumber() { cards.forEach(updateTitle); }

  function loadDocument(doc) {
    buildHeader(doc);
    els.cards.innerHTML = '';
    cards = [];
    (doc.questions || []).forEach(q => addCard(q));
    renumber();
  }

  // ── Assemble and validate ───────────────────────────────────────────────

  function parseCm(cm, issues, label) {
    try {
      return { ok: true, value: JSON.parse(cm.getValue()) };
    } catch (err) {
      issues.innerHTML = '';
      issues.appendChild(el('li', { 'data-kind': 'error', text: `${label}: invalid JSON — ${err.message}` }));
      return { ok: false };
    }
  }

  function assemble() {
    let ok = true;
    const head = parseCm(header.cm, header.issues, 'Document');
    ok = ok && head.ok;
    const questions = cards.map((card, i) => {
      const parsed = parseCm(card.cm, card.issues, `Question ${i + 1}`);
      ok = ok && parsed.ok;
      return parsed.value;
    });
    if (!ok) return null;
    return Object.assign({}, head.value, { questions: questions });
  }

  function issueTarget(card, path) {
    // Move the cursor to the input or option an issue refers to, else to the last key in the path.
    let question;
    try { question = JSON.parse(card.cm.getValue()); } catch (e) { return; }
    const segments = path.replace(/^questions\[\d+\]\.?/, '').match(/[A-Za-z_]+|\[\d+\]/g) || [];
    let node = question;
    let needle = null;
    segments.forEach(seg => {
      if (node === undefined || node === null) return;
      node = seg.startsWith('[') ? node[Number(seg.slice(1, -1))] : node[seg];
      if (node && typeof node === 'object' && typeof node.id === 'string') needle = `"id": "${node.id}"`;
      else if (!seg.startsWith('[')) needle = `"${seg}"`;
    });
    const text = card.cm.getValue();
    const offset = needle ? text.indexOf(needle) : -1;
    if (offset >= 0) {
      const pos = card.cm.posFromIndex(offset);
      card.cm.focus();
      card.cm.setCursor(pos);
      card.cm.scrollIntoView(pos, 80);
    }
  }

  function showIssues(errors, warnings) {
    header.issues.innerHTML = '';
    cards.forEach(c => { c.issues.innerHTML = ''; });
    const add = (issue, kind) => {
      const match = /^questions\[(\d+)\]/.exec(issue.path || '');
      const card = match ? cards[Number(match[1])] : null;
      const list = card ? card.issues : header.issues;
      const relative = card ? issue.path.replace(/^questions\[\d+\]\.?/, '') : issue.path;
      const item = el('li', { 'data-kind': kind }, [
        kind === 'error' ? '✗ ' : '⚠ ',
        relative ? el('code', { text: relative }) : '',
        relative ? ' ' : '',
        issue.message,
      ]);
      if (card) item.addEventListener('click', () => issueTarget(card, issue.path));
      list.appendChild(item);
    };
    (errors || []).forEach(e => add(e, 'error'));
    (warnings || []).forEach(w => add(w, 'warn'));
  }

  async function previewSubmit(input, raw, tryNumber) {
    const data = await api('/gp/api/preview/grade', { input: input, raw: raw, try: tryNumber });
    if (!data.ok) throw new Error(data.error || 'Preview grading failed.');
    return data;
  }

  function renderPreview(card, question, preview) {
    card.preview.innerHTML = '';
    if (!preview) {
      card.preview.appendChild(el('p', { class: 'gpe-preview-empty', text: 'Fix the errors on this card to preview it.' }));
      return;
    }
    const host = el('div');
    const done = el('div', { class: 'gpe-done', hidden: '' }, ['✓ Question complete in preview. ']);
    const restart = el('button', { class: 'gpe-btn', type: 'button', text: 'Restart preview' });
    restart.addEventListener('click', () => renderPreview(card, question, preview));
    done.appendChild(restart);
    card.preview.appendChild(host);
    card.preview.appendChild(done);
    try {
      GPRenderer.renderQuestion(host, question, {
        svg: preview.svg, check: GPRenderer.statelessCheck(previewSubmit), onComplete: () => { done.hidden = false; },
      });
    } catch (err) {
      card.preview.innerHTML = '';
      card.preview.appendChild(el('p', { class: 'gpe-preview-empty', text: `Preview failed: ${err.message}` }));
    }
  }

  async function validateAndPreview(onlyCard) {
    const doc = assemble();
    if (!doc) { showMessage('error', 'Fix the invalid JSON before validating.'); return null; }
    const data = await api('/gp/api/validate', { document: doc });
    if (data.httpStatus >= 400 && !data.errors) { showMessage('error', data.error || 'Validation failed.'); return null; }
    showIssues(data.errors, data.warnings);
    cards.forEach((card, i) => {
      if (!onlyCard || onlyCard === card) renderPreview(card, doc.questions[i], data.previews[i]);
    });
    renumber();
    if (data.ok) showMessage(data.warnings.length ? 'warn' : 'ok',
      data.warnings.length ? `Valid, with ${data.warnings.length} warning(s).` : 'Valid.');
    else showMessage('error', `${data.errors.length} error(s). See the highlighted cards.`);
    return data;
  }

  // ── Save, publish, discard ──────────────────────────────────────────────

  async function save() {
    const doc = assemble();
    if (!doc) { showMessage('error', 'Fix the invalid JSON before saving. Your edits are kept.'); return false; }
    const url = info.code ? `/gp/api/${encodeURIComponent(info.code)}/draft` : '/gp/api/upload';
    const data = await api(url, { document: doc });
    if (!data.ok) {
      if (data.errors) showIssues(data.errors, data.warnings);
      showMessage('error', (data.error || 'Save failed.') + ' Your edits are kept.');
      return false;
    }
    if (!info.code) {
      sessionStorage.removeItem(NEW_DOC_KEY);
      dirty = false;
      window.location.href = data.edit_url;
      return true;
    }
    info = Object.assign(info, data);
    setDirty(false);
    showIssues([], data.warnings);
    showMessage(data.warnings.length ? 'warn' : 'ok', data.warnings.length
      ? `Draft saved with ${data.warnings.length} warning(s).` : 'Draft saved.');
    return true;
  }

  async function publish() {
    if (dirty && !(await save())) return;
    if (info.status === 'published') { showMessage('warn', 'There are no draft changes to publish.'); return; }
    const next = (info.version || 0) + 1;
    if (!confirm(`Publish ${info.code} as version ${next}? Students who already started keep their current version.`)) return;
    const data = await api(`/gp/api/${encodeURIComponent(info.code)}/publish`, {});
    if (!data.ok) {
      if (data.errors) showIssues(data.errors, data.warnings);
      showMessage('error', data.error || 'Publish failed.');
      return;
    }
    info = Object.assign(info, data);
    renderStatus();
    showMessage('ok', `Published version ${data.version}.`);
  }

  async function discard() {
    if (!confirm('Discard the saved draft and revert to the published version?')) return;
    const data = await api(`/gp/api/${encodeURIComponent(info.code)}/discard-draft`, {});
    if (!data.ok) { showMessage('error', data.error || 'Discard failed.'); return; }
    await load();
    showMessage('ok', 'Draft discarded.');
  }

  // ── Full JSON ───────────────────────────────────────────────────────────

  function toggleFull() {
    const opening = els.full.hidden;
    if (opening) {
      const doc = assemble();
      if (!doc) { showMessage('error', 'Fix the invalid JSON on the cards first.'); return; }
      els.full.hidden = false;
      if (!fullCm) {
        fullCm = CodeMirror(els.fullEditor, {
          mode: { name: 'javascript', json: true }, lineNumbers: true, matchBrackets: true,
          autoCloseBrackets: true, tabSize: 2, indentUnit: 2, lineWrapping: true,
        });
      }
      fullCm.setValue(pretty(doc));
      fullCm.refresh();
    } else {
      els.full.hidden = true;
    }
    els.fullToggle.textContent = els.full.hidden ? 'Full JSON' : 'Hide full JSON';
  }

  async function applyFull() {
    let doc;
    try { doc = JSON.parse(fullCm.getValue()); } catch (err) { showMessage('error', `Full JSON is invalid: ${err.message}`); return; }
    if (!doc || typeof doc !== 'object' || !Array.isArray(doc.questions)) {
      showMessage('error', 'The document needs a "questions" array.');
      return;
    }
    loadDocument(doc);
    setDirty(true);
    toggleFull();
    await validateAndPreview();
  }

  // ── Load ────────────────────────────────────────────────────────────────

  function nextQuestionId() {
    const used = new Set(cards.map(c => { try { return JSON.parse(c.cm.getValue()).id; } catch (e) { return null; } }));
    let n = cards.length + 1;
    while (used.has(`Q${String(n).padStart(2, '0')}`)) n += 1;
    return `Q${String(n).padStart(2, '0')}`;
  }

  async function load() {
    let doc;
    if (CODE) {
      const data = await api(`/gp/api/${encodeURIComponent(CODE)}`);
      if (!data.ok) { showMessage('error', data.error || 'Could not load the GP.'); return; }
      info = data;
      doc = data.document;
    } else {
      const stored = sessionStorage.getItem(NEW_DOC_KEY);
      try { doc = stored ? JSON.parse(stored) : null; } catch (e) { doc = null; }
      doc = doc || { schema_version: '1.0', title: 'New guided practice', questions: [] };
      info = { code: null, status: 'new', version: null };
    }
    loadDocument(doc);
    setDirty(!CODE);
    if (cards.length) await validateAndPreview();
  }

  els.add.addEventListener('click', () => {
    const card = addCard({
      id: nextQuestionId(), instruction: 'Write the instruction.', content: ['Answer: {{answer}}'],
      inputs: [{ id: 'answer', label: 'Answer', type: 'integer', answers: [0],
        default_hint: 'Write a hint.', solution: 'Write the worked solution.' }],
    });
    setDirty(true);
    card.cm.focus();
    card.root.scrollIntoView({ behavior: 'smooth', block: 'start' });
  });
  els.validate.addEventListener('click', () => validateAndPreview());
  els.save.addEventListener('click', save);
  els.publish.addEventListener('click', publish);
  els.discard.addEventListener('click', discard);
  els.fullToggle.addEventListener('click', toggleFull);
  els.fullApply.addEventListener('click', applyFull);
  window.addEventListener('beforeunload', event => {
    if (dirty) { event.preventDefault(); event.returnValue = ''; }
  });

  Sortable.create(els.cards, {
    handle: '.gpe-handle', animation: 150,
    onEnd: () => {
      cards = Array.from(els.cards.children).map(node => node._card);
      setDirty(true);
      renumber();
    },
  });

  load();
})();
