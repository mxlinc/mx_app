/* Guided Practice question renderer, shared by admin preview and the student player.
 *
 *   const view = GPRenderer.renderQuestion(container, question, {
 *     svg,                  // server-sanitized SVG string (never the raw authored SVG)
 *     check(entries),       // entries: [{input, raw, try}] -> Promise<{status: 'invalid', items: [{input, guidance}]}
 *                           //   | {status: 'graded', results: {inputId: evaluate_try result}}>
 *     acknowledge(),        // optional async hook run when Next is pressed on a finished question
 *     onComplete(),         // Next pressed after every answer is resolved
 *     onStateChange(state), // after every transition (for persistence)
 *     state,                // optional state to restore
 *   });
 *
 * The student fills every box and presses Next; all unresolved answers are checked together.
 * Each answer keeps its single retry: a first wrong answer gets its hint, a second is revealed.
 *
 * Grading is always done by the server; this module only manages interaction.
 */
(function (global) {
  'use strict';

  // {{id}}, or {{4/id}} / {{id/15}}: a fraction with one given part and the input in place of the other.
  const PLACEHOLDER_RE = /\{\{\s*([A-Za-z0-9_]+)(?:\s*\/\s*([A-Za-z0-9_]+))?\s*\}\}/g;
  const MATH_DELIMITERS = [
    { left: '$$', right: '$$', display: true },
    { left: '$', right: '$', display: false },
  ];

  function el(tag, attrs, children) {
    const node = document.createElement(tag);
    Object.entries(attrs || {}).forEach(([key, value]) => {
      if (value === undefined || value === null || value === false) return;
      if (key === 'class') node.className = value;
      else if (key === 'text') node.textContent = value;
      else node.setAttribute(key, value === true ? '' : value);
    });
    (children || []).forEach(child => node.appendChild(typeof child === 'string' ? document.createTextNode(child) : child));
    return node;
  }

  function renderMath(node) {
    if (typeof global.renderMathInElement === 'function') {
      global.renderMathInElement(node, { delimiters: MATH_DELIMITERS, throwOnError: false });
    }
    return node;
  }

  function mathText(tag, text, attrs) {
    return renderMath(el(tag, Object.assign({ text: text }, attrs || {})));
  }

  // One sentence per line: break after . ? ! followed by a space and a capital letter or math,
  // outside $…$ math. Decimals (0.6) and mid-sentence punctuation are untouched.
  const MATH_RE = /\$\$[\s\S]+?\$\$|\$[^$]+?\$/g;
  function sentenceLines(text) {
    const math = [];
    const masked = String(text).replace(MATH_RE, m => `\u0000${math.push(m) - 1}\u0000`);
    return masked.replace(/([.?!])[ \t]+(?=[A-Z("'\u0000])/g, '$1\n')
      .replace(/\u0000(\d+)\u0000/g, (_, i) => math[Number(i)]);
  }

  function plainLabel(text) {
    return String(text).replace(/\$+/g, '').replace(/\\frac\{([^}]*)\}\{([^}]*)\}/g, '$1/$2').replace(/\\/g, '');
  }

  function parseViewBox(svgText) {
    const match = /viewBox\s*=\s*["']([^"']+)["']/.exec(svgText || '');
    if (!match) return null;
    const parts = match[1].trim().split(/[\s,]+/).map(Number);
    return parts.length === 4 && parts.every(Number.isFinite) && parts[2] > 0 && parts[3] > 0 ? parts : null;
  }

  function percentRect(rect, viewBox) {
    const [vx, vy, vw, vh] = viewBox;
    return `left:${((rect.x - vx) / vw) * 100}%;top:${((rect.y - vy) / vh) * 100}%;` +
      `width:${(rect.width / vw) * 100}%;height:${(rect.height / vh) * 100}%;`;
  }

  function splitAnswer(type, answer) {
    const text = String(answer);
    if (type === 'fraction') {
      const [n, d] = text.split('/');
      return { n: n, d: d };
    }
    if (type === 'mixed') {
      const [w, frac] = text.split(' ');
      const [n, d] = frac.split('/');
      return { w: w, n: n, d: d };
    }
    return text;
  }

  function answerText(input, answer) {
    if (input.type === 'choice') {
      const option = (input.options || []).find(o => o.id === answer);
      return option ? option.label : String(answer);
    }
    if (input.type === 'fraction') {
      const parts = splitAnswer('fraction', answer);
      return `$\\frac{${parts.n}}{${parts.d}}$`;
    }
    if (input.type === 'mixed') {
      const parts = splitAnswer('mixed', answer);
      return `$${parts.w}\\frac{${parts.n}}{${parts.d}}$`;
    }
    return input.type === 'percent' ? `${answer}%` : String(answer);
  }

  // ── Widgets ────────────────────────────────────────────────────────────

  function box(label, extraClass) {
    return el('input', {
      class: 'gp-box' + (extraClass ? ' ' + extraClass : ''), type: 'text', inputmode: 'decimal',
      autocomplete: 'off', autocapitalize: 'off', spellcheck: 'false', 'aria-label': label,
    });
  }

  function textWidget(input) {
    const field = box(input.label);
    const children = [field];
    if (input.type === 'percent') children.push(el('span', { class: 'gp-suffix', text: '%', 'aria-hidden': 'true' }));
    const root = el('span', { class: 'gp-widget', 'data-input': input.id }, children);
    return {
      root: root, fields: [field],
      raw: () => field.value,
      complete: () => field.value.trim() !== '',
      set: value => { field.value = value; },
    };
  }

  function fractionParts(input, prefix) {
    const n = box(`${prefix}numerator`);
    const d = box(`${prefix}denominator`);
    const frac = el('span', { class: 'gp-frac' }, [n, el('span', { class: 'gp-frac-bar', 'aria-hidden': 'true' }), d]);
    return { n: n, d: d, frac: frac };
  }

  function fractionWidget(input) {
    const parts = fractionParts(input, `${input.label}, `);
    const root = el('span', { class: 'gp-widget', 'data-input': input.id, role: 'group', 'aria-label': input.label }, [parts.frac]);
    return {
      root: root, fields: [parts.n, parts.d],
      raw: () => ({ n: parts.n.value, d: parts.d.value }),
      complete: () => parts.n.value.trim() !== '' && parts.d.value.trim() !== '',
      set: value => { parts.n.value = value.n; parts.d.value = value.d; },
    };
  }

  function mixedWidget(input) {
    const whole = box(`${input.label}, whole number`, 'gp-whole');
    const parts = fractionParts(input, `${input.label}, `);
    const root = el('span', { class: 'gp-widget gp-mixed', 'data-input': input.id, role: 'group', 'aria-label': input.label },
      [whole, parts.frac]);
    return {
      root: root, fields: [whole, parts.n, parts.d],
      raw: () => ({ w: whole.value, n: parts.n.value, d: parts.d.value }),
      complete: () => [whole, parts.n, parts.d].every(f => f.value.trim() !== ''),
      set: value => { whole.value = value.w; parts.n.value = value.n; parts.d.value = value.d; },
    };
  }

  function choiceWidget(input, viewBox, visual) {
    const usesRegions = (input.options || []).some(o => o.region);
    const buttons = {};
    const fields = [];
    let root;
    if (usesRegions) {
      root = el('span', { class: 'gp-widget gp-visually-hidden', 'data-input': input.id });
      input.options.forEach(option => {
        const button = el('button', {
          type: 'button', class: 'gp-region', 'data-option': option.id,
          'aria-label': `${plainLabel(input.label)}: ${plainLabel(option.label)}`,
          style: percentRect(option.region, viewBox),
        });
        visual.appendChild(button);
        buttons[option.id] = button;
        fields.push(button);
      });
    } else {
      root = el('span', { class: 'gp-widget gp-choices', 'data-input': input.id, role: 'group', 'aria-label': plainLabel(input.label) });
      input.options.forEach(option => {
        const button = mathText('button', option.label, { type: 'button', class: 'gp-option', 'data-option': option.id });
        root.appendChild(button);
        buttons[option.id] = button;
        fields.push(button);
      });
    }
    const widget = {
      root: root, fields: fields, buttons: buttons, choice: true, selected: null,
      raw: () => widget.selected,
      complete: () => widget.selected !== null,
      set: value => { widget.selected = value; },
    };
    return widget;
  }

  function createWidget(input, viewBox, visual) {
    if (input.type === 'choice') return choiceWidget(input, viewBox, visual);
    if (input.type === 'fraction') return fractionWidget(input);
    if (input.type === 'mixed') return mixedWidget(input);
    return textWidget(input);
  }

  // ── Question view ──────────────────────────────────────────────────────

  function renderQuestion(container, question, options) {
    const opts = options || {};
    const inputs = question.inputs;
    // strict = check as you go: one box at a time, each checked when it is completed.
    // free (default) = check at the end: fill every box, then Next checks them all.
    const stepwise = question.input_sequence === 'strict';
    const widgets = {};
    const state = {
      inputs: {},           // id -> {status: open|retry|resolved, outcome, tries, value, wrong}
      question_done: false, // every answer resolved; the next Next moves on
      feedback: null,       // {items: [{kind: correct|hint|solution|guidance, input, message, answer, solution}]}
    };
    inputs.forEach(input => { state.inputs[input.id] = { status: 'open', outcome: null, tries: 0, value: null, wrong: null }; });
    const busy = {};

    container.innerHTML = '';
    const root = el('div', { class: 'gp-question' });
    container.appendChild(root);
    root.appendChild(mathText('p', sentenceLines(question.instruction), { class: 'gp-instruction' }));

    let visual = null;
    const viewBox = parseViewBox(opts.svg);
    if (question.visual && opts.svg && viewBox) {
      visual = el('div', {
        class: 'gp-visual', role: 'group', 'aria-label': question.visual.description,
        style: `aspect-ratio:${viewBox[2]} / ${viewBox[3]};max-width:${Math.round(viewBox[2] * 1.75)}px;`,
      });
      const svgHost = el('div', { class: 'gp-svg', 'aria-hidden': 'true' });
      svgHost.innerHTML = opts.svg;  // sanitized by the server (gp/svg.py)
      visual.appendChild(svgHost);
      root.appendChild(visual);
    }

    inputs.forEach(input => {
      const widget = createWidget(input, viewBox, visual);
      widgets[input.id] = widget;
      if (input.overlay && visual) {
        const holder = el('div', { class: 'gp-overlay', style: percentRect(input.overlay, viewBox) }, [widget.root]);
        visual.appendChild(holder);
      }
    });

    (question.content || []).forEach(line => {
      const lineNode = el('div', { class: 'gp-line' });
      let last = 0;
      line.replace(PLACEHOLDER_RE, (match, first, second, offset) => {
        if (offset > last) lineNode.appendChild(document.createTextNode(sentenceLines(line.slice(last, offset))));
        let node = document.createTextNode(match);
        if (second === undefined) {
          if (widgets[first]) node = widgets[first].root;
        } else {
          const inputTop = !/^\d+$/.test(first);
          const id = inputTop ? first : second;
          const fixed = inputTop ? second : first;
          if (widgets[id] && /^\d+$/.test(fixed)) {
            const given = el('span', { class: 'gp-frac-given', text: fixed });
            const bar = el('span', { class: 'gp-frac-bar', 'aria-hidden': 'true' });
            node = el('span', { class: 'gp-frac gp-frac-partial' },
              inputTop ? [widgets[id].root, bar, given] : [given, bar, widgets[id].root]);
          }
        }
        lineNode.appendChild(node);
        last = offset + match.length;
        return match;
      });
      if (last < line.length) lineNode.appendChild(document.createTextNode(sentenceLines(line.slice(last))));
      root.appendChild(renderMath(lineNode));
    });

    const feedback = el('div', { class: 'gp-feedback', role: 'status', 'aria-live': 'polite' });
    const nextButton = el('button', { type: 'button', class: 'gp-next', text: 'Next' });
    const actions = el('div', { class: 'gp-actions' }, [nextButton]);
    root.appendChild(feedback);
    root.appendChild(actions);

    function inputDef(id) { return inputs.find(i => i.id === id); }
    function unresolved() { return inputs.filter(i => state.inputs[i.id].status !== 'resolved'); }
    function current() { return stepwise ? unresolved().slice(0, 1) : unresolved(); }
    function editable(id) {
      return !state.question_done && !busy.check && current().some(i => i.id === id);
    }
    function allFilled() { return current().every(i => widgets[i.id].complete()); }

    function refresh() {
      inputs.forEach(input => {
        const widget = widgets[input.id];
        const s = state.inputs[input.id];
        const open = editable(input.id);
        widget.fields.forEach(field => {
          const wrongOption = widget.choice && field.dataset.option === s.wrong;
          field.disabled = !open || wrongOption;
        });
        widget.root.dataset.state = s.status === 'resolved' ? (s.outcome === 'incorrect' ? 'revealed' : 'correct')
          : s.status === 'retry' ? 'retry' : '';
        if (widget.choice) {
          Object.entries(widget.buttons).forEach(([optionId, button]) => {
            let mark = '';
            if (s.status === 'resolved' && optionId === s.value) mark = s.outcome === 'incorrect' ? 'revealed' : 'correct';
            else if (optionId === s.wrong) mark = 'wrong';
            else if (s.status !== 'resolved' && optionId === widget.selected) mark = 'selected';
            if (mark) button.dataset.state = mark; else delete button.dataset.state;
            button.setAttribute('aria-pressed', mark === 'selected' || mark === 'correct' ? 'true' : 'false');
          });
        }
        updateMark(input);
      });
      nextButton.disabled = Boolean(busy.check || busy.next || (!state.question_done && !allFilled()));
      actions.hidden = stepwise && !state.question_done;
    }

    function updateMark(input) {
      const widget = widgets[input.id];
      const s = state.inputs[input.id];
      let mark = widget.root.querySelector(':scope > .gp-mark');
      const text = s.status === 'resolved' ? (s.outcome === 'incorrect' ? '•' : '✓') : '';
      if (!text || widget.choice) { if (mark) mark.remove(); return; }
      if (!mark) {
        mark = el('span', { class: 'gp-mark' });
        widget.root.appendChild(mark);
      }
      mark.className = 'gp-mark ' + (text === '✓' ? 'gp-mark-correct' : 'gp-mark-revealed');
      mark.textContent = text;
      mark.setAttribute('aria-label', text === '✓' ? 'correct' : 'answer shown');
    }

    function showFeedback(fb) {
      state.feedback = fb;
      feedback.innerHTML = '';
      const items = (fb && fb.items) || [];
      if (!items.length && !(fb && fb.error)) { delete feedback.dataset.kind; return; }
      const kinds = items.map(item => item.kind);
      feedback.dataset.kind = ['guidance', 'hint', 'solution'].find(k => kinds.includes(k)) || 'correct';
      const labelled = inputs.length > 1;
      root.querySelectorAll('.gp-badge').forEach(badge => badge.remove());
      let number = 0;
      items.forEach(item => {
        const row = el('div', { class: 'gp-feedback-item', 'data-kind': item.kind });
        const def = item.input && inputDef(item.input);
        if (item.kind === 'correct') {
          row.appendChild(el('span', { class: 'gp-feedback-title', text: '✓ Correct.' }));
        } else {
          if (labelled && def) {
            // The same number marks the box and its hint below.
            number += 1;
            row.appendChild(el('span', { class: 'gp-badge gp-badge-list', text: String(number), 'aria-hidden': 'true' }));
            badgeFor(item.input, item.kind).appendChild(el('span', {
              class: 'gp-badge', 'data-kind': item.kind, text: String(number), 'aria-hidden': 'true',
            }));
            row.appendChild(el('span', { class: 'gp-visually-hidden', text: `${plainLabel(def.label)}: ` }));
          }
          const lead = { hint: '✗ ', solution: 'Answer: ', guidance: '' }[item.kind];
          row.appendChild(el('span', { class: 'gp-feedback-title', text: lead }));
          if (item.kind === 'solution') {
            row.appendChild(mathText('span', answerText(def, item.answer)));
            row.appendChild(mathText('div', sentenceLines(item.solution)));
          } else {
            row.appendChild(mathText('span', sentenceLines(item.message)));
          }
        }
        feedback.appendChild(row);
      });
      if (fb.error) feedback.appendChild(el('div', { class: 'gp-feedback-error', text: fb.error }));
    }

    // Where a feedback number is pinned: the box itself, or for a choice the chosen/revealed option.
    function badgeFor(id, kind) {
      const widget = widgets[id];
      if (!widget.choice) return widget.root;
      const s = state.inputs[id];
      const optionId = kind === 'solution' ? s.value : (s.wrong || widget.selected);
      return widget.buttons[optionId] || Object.values(widget.buttons)[0];
    }

    function buildFeedback(results) {
      const items = [];
      inputs.forEach(input => {
        const r = results[input.id];
        if (!r) return;
        if (r.status === 'retry') items.push({ kind: 'hint', input: input.id, message: r.hint.message });
        if (r.status === 'revealed') items.push({ kind: 'solution', input: input.id, answer: r.answer, solution: r.solution });
      });
      return { items: items.length ? items : [{ kind: 'correct' }] };
    }

    function focusInput(id) {
      const widget = widgets[id];
      // Choice options and regions are never focused automatically: a focus ring on an
      // option the student has not chosen looks like a pre-selected answer.
      if (!widget || widget.choice) return;
      const field = widget.fields.find(f => !f.disabled && !f.value) || widget.fields.find(f => !f.disabled);
      if (field) {
        field.focus();
        if (field.select) field.select();
      }
    }

    function focusNext() {
      const open = current().filter(i => !widgets[i.id].choice);
      const next = open.find(i => !widgets[i.id].complete()) || open.find(i => state.inputs[i.id].status === 'retry') || open[0];
      if (next) focusInput(next.id);
    }

    function emit() {
      if (typeof opts.onStateChange === 'function') opts.onStateChange(JSON.parse(JSON.stringify(state)));
    }

    function errorMessage(err) { return (err && err.message) || 'Could not save. Try again.'; }

    async function onNext(fromBlur) {
      if (busy.check || busy.next) return;
      if (state.question_done) {
        if (typeof opts.acknowledge === 'function') {
          busy.next = true;
          refresh();
          try {
            await opts.acknowledge();
          } catch (err) {
            busy.next = false;
            showFeedback(Object.assign({}, state.feedback, { error: errorMessage(err) }));
            refresh();
            return;
          }
          busy.next = false;
        }
        if (typeof opts.onComplete === 'function') opts.onComplete();
        return;
      }
      if (!allFilled()) {
        if (fromBlur) return;
        showFeedback({ items: [{ kind: 'guidance', message: 'Fill in every box, then press Next.' }] });
        focusNext();
        return;
      }
      const entries = current().map(input => ({
        input: input, raw: widgets[input.id].raw(), try: state.inputs[input.id].tries + 1,
      }));
      const unchanged = entries.filter(e => state.inputs[e.input.id].status === 'retry' && !widgets[e.input.id].choice
        && JSON.stringify(e.raw) === JSON.stringify(state.inputs[e.input.id].value));
      if (unchanged.length) {
        if (fromBlur) return;  // leaving an unchanged wrong answer is not a new try
        showFeedback({ items: unchanged.map(e => ({ kind: 'guidance', input: e.input.id, message: 'Change this answer to try again.' })) });
        focusInput(unchanged[0].input.id);
        return;
      }
      busy.check = true;
      refresh();
      let res;
      try {
        res = await opts.check(entries);
      } catch (err) {
        busy.check = false;
        showFeedback(Object.assign({}, state.feedback, { error: errorMessage(err) }));
        refresh();
        return;
      }
      busy.check = false;
      if (res.status === 'invalid') {
        showFeedback({ items: res.items.map(item => ({ kind: 'guidance', input: item.input, message: item.guidance })) });
        refresh();
        focusInput(res.items[0].input);
        emit();
        return;
      }
      entries.forEach(entry => {
        const id = entry.input.id;
        const r = res.results[id];
        if (!r) return;
        const s = state.inputs[id];
        const widget = widgets[id];
        s.tries += 1;
        if (r.status === 'correct') {
          Object.assign(s, { status: 'resolved', outcome: r.outcome, value: entry.raw });
        } else if (r.status === 'retry') {
          Object.assign(s, { status: 'retry', value: entry.raw });
          if (widget.choice) { s.wrong = entry.raw; widget.selected = null; }
        } else {
          const value = entry.input.type === 'choice' ? r.answer : splitAnswer(entry.input.type, r.answer);
          Object.assign(s, { status: 'resolved', outcome: 'incorrect', value: value });
          widget.set(value);
        }
      });
      state.question_done = unresolved().length === 0;
      showFeedback(buildFeedback(res.results));
      refresh();
      emit();
      if (state.question_done) nextButton.focus(); else focusNext();
    }

    nextButton.addEventListener('click', onNext);

    inputs.forEach(input => {
      const widget = widgets[input.id];
      if (widget.choice) {
        Object.entries(widget.buttons).forEach(([optionId, button]) => {
          button.addEventListener('click', () => {
            if (!editable(input.id)) return;
            widget.selected = optionId;
            refresh();
            if (stepwise) onNext();
          });
        });
        return;
      }
      widget.fields.forEach(field => {
        field.addEventListener('input', refresh);
        field.addEventListener('keydown', event => {
          if (event.key !== 'Enter') return;
          event.preventDefault();
          if (allFilled()) onNext(); else focusNext();
        });
      });
      if (stepwise) {
        // Check as you go: leaving a completed box (not moving within a fraction) checks it.
        widget.root.addEventListener('focusout', event => {
          if (event.relatedTarget && widget.root.contains(event.relatedTarget)) return;
          if (widget.complete()) onNext(true);
        });
      }
    });

    function applyState(saved) {
      if (!saved || !saved.inputs) return;
      inputs.forEach(input => {
        const s = saved.inputs[input.id];
        if (!s) return;
        state.inputs[input.id] = Object.assign(state.inputs[input.id], s);
        if (s.value !== null && s.value !== undefined && input.type !== 'choice') widgets[input.id].set(s.value);
      });
      state.question_done = Boolean(saved.question_done);
      showFeedback(saved.feedback && saved.feedback.items ? saved.feedback : null);
    }

    applyState(opts.state);
    refresh();

    return {
      state: () => JSON.parse(JSON.stringify(state)),
      focus: () => { if (state.question_done) nextButton.focus(); else focusNext(); },
      complete: () => state.question_done,
    };
  }

  // check() for previews: grades each entry with a stateless one-answer grader.
  function statelessCheck(gradeOne) {
    return async entries => {
      const results = {};
      const invalid = [];
      for (const entry of entries) {
        const r = await gradeOne(entry.input, entry.raw, entry.try);
        if (r.status === 'invalid') invalid.push({ input: entry.input.id, guidance: r.guidance });
        results[entry.input.id] = r;
      }
      return invalid.length ? { status: 'invalid', items: invalid } : { status: 'graded', results: results };
    };
  }

  global.GPRenderer = { renderQuestion: renderQuestion, answerText: answerText, sentenceLines: sentenceLines,
    statelessCheck: statelessCheck };
})(window);
