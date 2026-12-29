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
 * A guided question (one with "steps") asks one step at a time instead, inside the highlighted line
 * of its checklist (or in a line of its own when the step has no prompt). Only the current step's
 * boxes are open, an arrow points at them, and they are checked as soon as they are filled. A wrong
 * answer clears the box; after two hints the answer is shown and the student presses "Got it".
 * Hints and shown answers sit under the current question; "Correct!" sits beside the one just answered.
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

  // Columns of digits: size and space the typed digits like the digits drawn in the diagram.
  // With a text size they are written normally instead, to match text on the same line.
  function digitStyle(rect, digits, viewBox, textSize) {
    const unit = 100 / viewBox[2];
    if (textSize) return `font-size:${textSize * unit}cqw;width:100%;text-align:center;`;
    const size = Math.min(rect.height * 0.88, (rect.width / digits) * 1.2);
    const gap = rect.width / digits - size * 0.6;
    return `font-size:${size * unit}cqw;letter-spacing:${gap * unit}cqw;padding-left:${(gap / 2) * unit}cqw;` +
      `width:calc(100% + ${gap * unit}cqw);`;
  }

  // Dashed arrow from a point to just outside a box, in viewBox units.
  function arrowSvg(from, rect, viewBox) {
    const cx = rect.x + rect.width / 2;
    const cy = rect.y + rect.height / 2;
    const dx = cx - from.x;
    const dy = cy - from.y;
    const length = Math.hypot(dx, dy) || 1;
    const inside = Math.min(dx ? (rect.width / 2 + 5) / Math.abs(dx) : Infinity, dy ? (rect.height / 2 + 5) / Math.abs(dy) : Infinity);
    if (inside >= 1) return '';
    const [ux, uy] = [dx / length, dy / length];
    const [tx, ty] = [cx - dx * inside, cy - dy * inside];
    const [bx, by] = [tx - ux * 11, ty - uy * 11];
    return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="${viewBox.join(' ')}">` +
      `<path class="gp-arrow-line" d="M${from.x} ${from.y} L${bx} ${by}"/>` +
      `<path class="gp-arrow-head" d="M${tx} ${ty} L${bx - uy * 7} ${by + ux * 7} L${bx + uy * 7} ${by - ux * 7} Z"/></svg>`;
  }

  // Checklist lines finished so far in the current round. A round restarts when the prompts do.
  function checklistProgress(checklist, steps, index) {
    let done = [];
    let last = -1;
    steps.slice(0, index + 1).forEach((step, i) => {
      const line = checklist.indexOf(step.prompt);
      if (line === -1) return;
      if (line <= last) done = [];
      last = line;
      if (i < index) done.push(line);
    });
    return { done: done, current: index < steps.length ? checklist.indexOf(steps[index].prompt) : -1 };
  }

  // ── Question view ──────────────────────────────────────────────────────

  function renderQuestion(container, question, options) {
    const opts = options || {};
    const inputs = question.inputs;
    const steps = question.steps ? question.steps.map(step => Object.assign({}, step)) : null;
    const guided = Boolean(steps);
    let paused = false;  // guided: an answer was just shown; "Got it" moves to the next step
    let failed = false;  // the last check could not be saved
    const widgets = {};
    const state = {
      inputs: {},           // id -> {status: open|retry|resolved, outcome, tries, value, wrong}
      question_done: false, // every answer resolved; the next Next moves on
      feedback: null,       // {items: [{kind: correct|hint|solution|guidance, input, message, answer, solution}]}
    };
    inputs.forEach(input => { state.inputs[input.id] = { status: 'open', outcome: null, tries: 0, value: null, wrong: null }; });
    const busy = {};

    container.innerHTML = '';
    const root = el('div', { class: 'gp-question' + (guided ? ' gp-guided' : '') });
    container.appendChild(root);
    root.appendChild(mathText('p', sentenceLines(question.instruction),
      { class: question.hide_instruction ? 'gp-visually-hidden' : 'gp-instruction' }));

    const panel = guided ? el('div', { class: 'gp-panel' }) : root;
    const announcer = el('div', { class: 'gp-visually-hidden', role: 'status', 'aria-live': 'polite' });
    const ask = el('div', { class: 'gp-ask' });
    const checklist = el('ul', { class: 'gp-checklist' });
    const ownLine = el('li', { class: 'gp-own-line' }, [el('div', { class: 'gp-prompt' })]);  // steps without a checklist prompt
    // Guided: content lines, feedback and buttons, kept directly under the current question.
    const slot = guided ? el('div', { class: 'gp-slot' }) : root;
    const arrow = el('div', { class: 'gp-arrow', 'aria-hidden': 'true' });
    const lines = [];     // guided: content lines, shown only with their step
    const holders = {};   // input id -> overlay element
    if (guided) {
      (question.checklist || []).forEach(text => {
        checklist.appendChild(el('li', {}, [mathText('div', text, { class: 'gp-prompt' })]));
      });
      checklist.appendChild(ownLine);
      ownLine.appendChild(slot);
      panel.append(announcer, checklist);
    }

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
        holders[input.id] = holder;
      }
      if (guided && input.type === 'integer') {
        widget.digits = digitCount(input);
        widget.fields[0].inputMode = 'numeric';
        widget.fields[0].maxLength = widget.digits;
        if (holders[input.id]) widget.fields[0].style.cssText = digitStyle(input.overlay, widget.digits, viewBox, input.text_size);
      }
    });
    if (guided) {
      if (visual) visual.appendChild(arrow);
      root.appendChild(panel);
    }

    // Students get the count from the server; previews have the answers themselves.
    function digitCount(input) {
      return input.digits || Math.max(...(input.answers || ['']).map(a => String(a).length), 1);
    }

    (question.content || []).forEach(line => {
      const lineNode = el('div', { class: 'gp-line' });
      const ids = [];
      let last = 0;
      line.replace(PLACEHOLDER_RE, (match, first, second, offset) => {
        if (offset > last) lineNode.appendChild(document.createTextNode(sentenceLines(line.slice(last, offset))));
        let node = document.createTextNode(match);
        if (second === undefined) {
          if (widgets[first]) { node = widgets[first].root; ids.push(first); }
        } else {
          const inputTop = !/^\d+$/.test(first);
          const id = inputTop ? first : second;
          const fixed = inputTop ? second : first;
          if (widgets[id] && /^\d+$/.test(fixed)) {
            ids.push(id);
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
      slot.appendChild(renderMath(lineNode));
      lines.push({ node: lineNode, ids: ids });
    });

    // Guided feedback moves with the current question, so it is read out by the announcer instead.
    const feedback = el('div', Object.assign({ class: 'gp-feedback' }, guided ? {} : { role: 'status', 'aria-live': 'polite' }));
    const nextButton = el('button', { type: 'button', class: 'gp-next', text: 'Next' });
    const actions = el('div', { class: 'gp-actions' }, [nextButton]);
    slot.appendChild(feedback);
    slot.appendChild(actions);

    function inputDef(id) { return inputs.find(i => i.id === id); }
    function unresolved() { return inputs.filter(i => state.inputs[i.id].status !== 'resolved'); }
    function resolved(id) { return state.inputs[id].status === 'resolved'; }
    function stepIndex() {
      const index = steps.findIndex(step => step.inputs.some(id => !resolved(id)));
      return index === -1 ? steps.length : index;
    }
    function current() {
      if (!guided) return unresolved();
      const step = steps[stepIndex()];
      return step ? unresolved().filter(i => step.inputs.includes(i.id)) : [];
    }
    function editable(id) {
      return !state.question_done && !busy.check && !paused && current().some(i => i.id === id);
    }
    function allFilled() { return current().every(i => widgets[i.id].complete()); }
    // Every digit typed, so the step can be checked without a button.
    function digitsTyped() {
      return current().every(i => widgets[i.id].digits && widgets[i.id].raw().length >= widgets[i.id].digits);
    }
    // Pause on a shown answer once its step is finished, so the student can read why.
    function needsPause() {
      return guided && !state.question_done && ((state.feedback && state.feedback.items) || [])
        .some(item => item.kind === 'solution' && steps.some(step => step.inputs.includes(item.input) && step.inputs.every(resolved)));
    }

    function refreshGuided() {
      const index = Math.max(0, stepIndex() - (paused ? 1 : 0));
      const step = steps[index];
      const progress = checklistProgress(question.checklist || [], steps, index);
      const prompts = Array.from(checklist.children).slice(0, -1);
      prompts.forEach((line, i) => {
        line.dataset.state = i === progress.current ? 'current' : progress.done.includes(i) ? 'done'
          : progress.current === -1 ? 'skipped' : '';
        if (i === progress.current) line.setAttribute('aria-current', 'step'); else line.removeAttribute('aria-current');
        const note = line.dataset.state === 'skipped' && steps[Math.min(index, steps.length - 1)].skipped_note;
        if (note) line.firstChild.dataset.note = note; else delete line.firstChild.dataset.note;
      });
      ownLine.hidden = progress.current !== -1;
      ownLine.dataset.state = !step ? 'solved' : step.quiet ? 'quiet' : 'current';
      const text = step ? step.ask || '' : '✓ You solved it!';
      const line = prompts[progress.current] || ownLine;
      if (ask.dataset.key !== `${index}:${text}`) {
        ask.dataset.key = `${index}:${text}`;
        ask.textContent = text;
        renderMath(ask);
        line.firstChild.appendChild(ask);
        line.appendChild(slot);
      }
      // "Correct!" belongs beside the question just answered, not the one now being asked.
      const items = (state.feedback && state.feedback.items) || [];
      const correct = items.some(item => item.kind === 'correct');
      const praised = correct && step && index > 0 ? (question.checklist || []).indexOf(steps[index - 1].prompt) : -1;
      prompts.forEach((prompt, i) => { if (i === praised) prompt.dataset.praise = ''; else delete prompt.dataset.praise; });
      const spoken = plainLabel([
        ...items.map(item => (item.kind === 'correct' ? 'Correct!' : item.message || item.solution)),
        step && step.prompt, text,
      ].filter(Boolean).join(' '));
      if (announcer.textContent !== spoken) announcer.textContent = spoken;

      const inStep = id => Boolean(step && step.inputs.includes(id));
      inputs.forEach(input => {
        if (holders[input.id]) holders[input.id].hidden = !resolved(input.id) && !inStep(input.id);
        if (widgets[input.id].choice && (input.options || []).some(o => o.region)) {
          widgets[input.id].fields.forEach(button => { button.hidden = !resolved(input.id) && !inStep(input.id); });
        }
      });
      lines.forEach(line => { line.node.hidden = line.ids.length > 0 && !line.ids.some(inStep); });
      if (!visual) return;
      steps.forEach((s, i) => (s.show || []).forEach(id => {
        const part = visual.querySelector(`[id="gp-${question.id}-${id}"]`);
        if (part) part.setAttribute('visibility', i <= index ? 'visible' : 'hidden');
      }));
      const target = paused ? null : current().find(i => i.overlay && !widgets[i.id].complete()) || current().find(i => i.overlay);
      arrow.innerHTML = target && step.arrow_from ? arrowSvg(step.arrow_from, target.overlay, viewBox) : '';
    }

    function refresh() {
      inputs.forEach(input => {
        const widget = widgets[input.id];
        const s = state.inputs[input.id];
        const open = editable(input.id);
        widget.fields.forEach(field => {
          const wrongOption = widget.choice && field.dataset.option === s.wrong;
          // Guided text boxes are made read-only, never disabled: disabling the focused box while its
          // answer is checked would close the keyboard on a tablet at every step.
          if (guided && !widget.choice) {
            field.readOnly = !open && !busy.check;
            field.tabIndex = open ? 0 : -1;
          } else {
            field.disabled = !open || wrongOption;
          }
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
      nextButton.disabled = Boolean(busy.check || busy.next || (!state.question_done && !paused && !allFilled()));
      if (guided) {
        // Whole numbers check themselves, so a button here would only flash up between digits.
        const needsButton = failed || !current().every(i => widgets[i.id].digits);
        nextButton.textContent = state.question_done ? 'Next' : paused ? 'Got it' : failed ? 'Try again' : 'Check';
        actions.hidden = !state.question_done && !paused && (Boolean(busy.check) || !needsButton || !allFilled());
        refreshGuided();
      }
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
      root.querySelectorAll('.gp-badge').forEach(badge => badge.remove());
      const items = ((fb && fb.items) || []).filter(item => !guided || item.kind !== 'correct');
      if (!items.length && !(fb && fb.error)) { delete feedback.dataset.kind; return; }
      const kinds = items.map(item => item.kind);
      feedback.dataset.kind = ['guidance', 'hint', 'solution'].find(k => kinds.includes(k)) || 'correct';
      const labelled = guided ? steps.some(s => s.inputs.length > 1 && items.some(item => s.inputs.includes(item.input)))
        : inputs.length > 1;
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
          const wrote = guided && item.kind === 'hint' && !widgets[item.input].choice && state.inputs[item.input].value;
          const lead = { hint: typeof wrote === 'string' ? `✗ You wrote ${wrote}.` : '✗ ', solution: 'Answer: ', guidance: '' }[item.kind];
          row.appendChild(el('span', { class: 'gp-feedback-title', text: lead }));
          if (item.kind === 'solution') {
            row.appendChild(mathText('span', answerText(def, item.answer)));
            row.appendChild(mathText('div', sentenceLines(item.solution)));
          } else {
            row.appendChild(mathText(typeof wrote === 'string' ? 'div' : 'span', sentenceLines(item.message)));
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
      const usable = widget.fields.filter(f => !f.disabled && !f.readOnly);
      const field = usable.find(f => !f.value) || usable[0];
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

    async function onNext() {
      if (busy.check || busy.next) return;
      if (paused) {
        paused = false;
        showFeedback(null);
        refresh();
        focusNext();
        return;
      }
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
        showFeedback({ items: [{ kind: 'guidance', message: 'Fill in every box, then press Next.' }] });
        focusNext();
        return;
      }
      const entries = current().map(input => ({
        input: input, raw: widgets[input.id].raw(), try: state.inputs[input.id].tries + 1,
      }));
      const unchanged = guided ? [] : entries.filter(e => state.inputs[e.input.id].status === 'retry' && !widgets[e.input.id].choice
        && JSON.stringify(e.raw) === JSON.stringify(state.inputs[e.input.id].value));
      if (unchanged.length) {
        showFeedback({ items: unchanged.map(e => ({ kind: 'guidance', input: e.input.id, message: 'Change this answer to try again.' })) });
        focusInput(unchanged[0].input.id);
        return;
      }
      busy.check = true;
      failed = false;
      refresh();
      let res;
      try {
        res = await opts.check(entries);
      } catch (err) {
        busy.check = false;
        failed = true;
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
          else if (guided) widget.fields.forEach(field => { field.value = ''; });
        } else {
          const value = entry.input.type === 'choice' ? r.answer : splitAnswer(entry.input.type, r.answer);
          Object.assign(s, { status: 'resolved', outcome: 'incorrect', value: value });
          widget.set(value);
        }
      });
      state.question_done = unresolved().length === 0;
      if (res.step) steps[res.step.index].ask = res.step.ask;
      showFeedback(buildFeedback(res.results));
      paused = needsPause();
      refresh();
      emit();
      if (state.question_done || paused) nextButton.focus(); else focusNext();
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
            if (guided && allFilled()) onNext();
          });
        });
        return;
      }
      widget.fields.forEach(field => {
        field.addEventListener('beforeinput', event => { if (guided && busy.check) event.preventDefault(); });
        field.addEventListener('input', () => {
          if (widget.digits) field.value = field.value.replace(/\D/g, '');
          refresh();
          if (!guided) return;
          if (digitsTyped()) onNext();
          else if (widget.digits && field.value.length >= widget.digits) focusNext();
        });
        field.addEventListener('keydown', event => {
          if (event.key !== 'Enter') return;
          event.preventDefault();
          if (allFilled()) onNext(); else focusNext();
        });
      });
    });

    // Guided: an answer with too few digits is checked with Enter, or by leaving the box, which is
    // also what "Done" on a tablet keyboard does. Switching to another window does not count.
    if (guided) {
      root.addEventListener('focusout', event => {
        const to = event.relatedTarget;
        if (paused || state.question_done || busy.check || !document.hasFocus()) return;
        if (to && (to.closest('a, button') || current().some(i => widgets[i.id].root.contains(to)))) return;
        if (current().every(i => widgets[i.id].digits) && allFilled()) onNext();
      });
    }

    function applyState(saved) {
      if (!saved || !saved.inputs) return;
      inputs.forEach(input => {
        const s = saved.inputs[input.id];
        if (!s) return;
        state.inputs[input.id] = Object.assign(state.inputs[input.id], s);
        const cleared = guided && s.status === 'retry';
        if (s.value !== null && s.value !== undefined && input.type !== 'choice' && !cleared) widgets[input.id].set(s.value);
      });
      state.question_done = Boolean(saved.question_done);
      showFeedback(saved.feedback && saved.feedback.items ? saved.feedback : null);
      paused = needsPause();
    }

    applyState(opts.state);
    refresh();

    return {
      state: () => JSON.parse(JSON.stringify(state)),
      focus: () => { if (state.question_done || paused) nextButton.focus(); else focusNext(); },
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
    statelessCheck: statelessCheck, checklistProgress: checklistProgress };
})(window);
