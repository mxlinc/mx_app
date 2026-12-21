/* Guided Practice question renderer, shared by admin preview and the student player.
 *
 *   const view = GPRenderer.renderQuestion(container, question, {
 *     svg,                        // server-sanitized SVG string (never the raw authored SVG)
 *     submit(input, raw, tryNo),  // -> Promise<result>; result shapes match gp.grading.evaluate_try
 *     onComplete(),               // all logical answers resolved and acknowledged
 *     acknowledge(pendingInputId),// optional async hook run before Next takes effect (persistence)
 *     nextAtEnd,                  // show Next after a question's final correct answer instead of finishing
 *     onStateChange(state),       // after every transition (for persistence)
 *     state,                      // optional state to restore
 *   });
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
    return { root: root, fields: fields, buttons: buttons, choice: true, set: () => {} };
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
    const strict = question.input_sequence === 'strict';
    const widgets = {};
    const state = {
      inputs: {},           // id -> {status: open|retry|resolved, outcome, tries, value, wrong}
      pending: null,        // id awaiting Next after disclosure
      question_done: false, // nextAtEnd: every answer resolved, waiting for Next
      feedback: null,       // {kind, input, message, answer, solution}
    };
    inputs.forEach(input => { state.inputs[input.id] = { status: 'open', outcome: null, tries: 0, value: null, wrong: null }; });
    const lastSignature = {};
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
    const actions = el('div', { class: 'gp-actions', hidden: true }, [nextButton]);
    root.appendChild(feedback);
    root.appendChild(actions);

    function inputDef(id) { return inputs.find(i => i.id === id); }
    function unresolved() { return inputs.filter(i => state.inputs[i.id].status !== 'resolved'); }

    function editableIds() {
      if (state.pending) return [];
      const retrying = inputs.find(i => state.inputs[i.id].status === 'retry');
      if (retrying) return [retrying.id];
      const open = unresolved().map(i => i.id);
      return strict ? open.slice(0, 1) : open;
    }

    function refresh() {
      const editable = new Set(editableIds());
      inputs.forEach(input => {
        const widget = widgets[input.id];
        const s = state.inputs[input.id];
        widget.fields.forEach(field => {
          const wrongOption = widget.choice && field.dataset.option === s.wrong;
          field.disabled = !editable.has(input.id) || wrongOption;
        });
        widget.root.dataset.state = s.status === 'resolved' ? (s.outcome === 'incorrect' ? 'revealed' : 'correct')
          : s.status === 'retry' ? 'retry' : '';
        if (input.id === state.pending) widget.root.dataset.state = 'revealed';
        if (widget.choice) {
          Object.entries(widget.buttons).forEach(([optionId, button]) => {
            let mark = '';
            if (optionId === s.wrong) mark = 'wrong';
            if (s.status === 'resolved' || input.id === state.pending) {
              if (optionId === s.value) mark = s.outcome === 'incorrect' || input.id === state.pending ? 'revealed' : 'correct';
            }
            if (mark) button.dataset.state = mark; else delete button.dataset.state;
          });
        }
        updateMark(input);
      });
      actions.hidden = !state.pending && !state.question_done;
    }

    function updateMark(input) {
      const widget = widgets[input.id];
      const s = state.inputs[input.id];
      let mark = widget.root.querySelector(':scope > .gp-mark');
      const text = s.status === 'resolved' ? (s.outcome === 'incorrect' ? '•' : '✓') : (input.id === state.pending ? '•' : '');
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
      if (!fb) { delete feedback.dataset.kind; return; }
      feedback.dataset.kind = fb.kind;
      const titles = { hint: 'Not quite.', guidance: '', solution: 'Answer:', correct: '✓ Correct.' };
      if (titles[fb.kind]) feedback.appendChild(el('span', { class: 'gp-feedback-title', text: titles[fb.kind] }));
      if (fb.kind === 'solution') {
        feedback.appendChild(mathText('span', answerText(inputDef(fb.input), fb.answer)));
        feedback.appendChild(mathText('div', sentenceLines(fb.solution)));
      } else if (fb.message) {
        feedback.appendChild(mathText('span', sentenceLines(fb.message)));
      }
      if (fb.error) feedback.appendChild(el('div', { class: 'gp-feedback-error', text: fb.error }));
    }

    function focusInput(id) {
      const widget = widgets[id];
      // Choice options and regions are never focused automatically: a focus ring on an
      // option the student has not chosen looks like a pre-selected answer.
      if (!widget || widget.choice) return;
      const field = widget.fields.find(f => !f.disabled);
      if (field) {
        field.focus();
        if (field.select) field.select();
      }
    }

    function focusNext() {
      const next = editableIds()[0];
      if (next) focusInput(next);
    }

    function emit() {
      if (typeof opts.onStateChange === 'function') opts.onStateChange(JSON.parse(JSON.stringify(state)));
    }

    function checkComplete() {
      if (!state.pending && !state.question_done && unresolved().length === 0 && typeof opts.onComplete === 'function') {
        opts.onComplete();
      }
    }

    async function submit(id, raw, destination) {
      const s = state.inputs[id];
      if (busy[id] || s.status === 'resolved' || state.pending || !editableIds().includes(id)) return;
      const signature = JSON.stringify(raw);
      if (lastSignature[id] === signature) return;  // unchanged since the last graded or rejected value
      busy[id] = true;
      let result;
      try {
        result = await opts.submit(inputDef(id), raw, s.tries + 1);
      } catch (err) {
        busy[id] = false;
        showFeedback({ kind: 'guidance', input: id, message: (err && err.message) || 'Could not save. Try again.' });
        return;
      }
      busy[id] = false;

      if (result.status === 'invalid') {
        lastSignature[id] = signature;
        showFeedback({ kind: 'guidance', input: id, message: result.guidance });
        if (!destination) focusInput(id);
        emit();
        return;
      }
      lastSignature[id] = signature;
      s.tries += 1;
      if (result.status === 'correct') {
        s.status = 'resolved';
        s.outcome = result.outcome;
        s.value = raw;
        showFeedback({ kind: 'correct', input: id });
        if (opts.nextAtEnd && unresolved().length === 0) {
          // Last answer of the question: wait for Next instead of moving on immediately.
          state.question_done = true;
          refresh();
          nextButton.focus();
        } else {
          refresh();
          const target = destination && root.contains(destination) && !destination.disabled ? destination : null;
          if (target) target.focus(); else focusNext();
        }
      } else if (result.status === 'retry') {
        s.status = 'retry';
        if (inputDef(id).type === 'choice') s.wrong = raw;
        showFeedback({ kind: 'hint', input: id, message: result.hint.message });
        refresh();
        focusInput(id);
      } else if (result.status === 'revealed') {
        s.status = 'revealed';
        s.outcome = 'incorrect';
        s.value = inputDef(id).type === 'choice' ? result.answer : splitAnswer(inputDef(id).type, result.answer);
        widgets[id].set(s.value);
        state.pending = id;
        showFeedback({ kind: 'solution', input: id, answer: result.answer, solution: result.solution });
        refresh();
        nextButton.focus();
      }
      emit();
      checkComplete();
    }

    async function acknowledge() {
      if ((!state.pending && !state.question_done) || busy.__next) return;
      if (typeof opts.acknowledge === 'function') {
        busy.__next = true;
        nextButton.disabled = true;
        try {
          await opts.acknowledge(state.pending);
        } catch (err) {
          showFeedback(Object.assign({}, state.feedback, { error: (err && err.message) || 'Could not save. Try again.' }));
          return;
        } finally {
          busy.__next = false;
          nextButton.disabled = false;
        }
      }
      if (state.pending) {
        state.inputs[state.pending].status = 'resolved';
        state.pending = null;
      }
      state.question_done = false;
      showFeedback(null);
      refresh();
      emit();
      focusNext();
      checkComplete();
    }

    nextButton.addEventListener('click', acknowledge);

    inputs.forEach(input => {
      const widget = widgets[input.id];
      if (widget.choice) {
        Object.entries(widget.buttons).forEach(([optionId, button]) => {
          button.addEventListener('click', () => submit(input.id, optionId, null));
        });
        return;
      }
      widget.fields.forEach(field => {
        field.addEventListener('keydown', event => {
          if (event.key === 'Enter') {
            event.preventDefault();
            submit(input.id, widget.raw(), null);
          }
        });
      });
      widget.root.addEventListener('focusout', event => {
        const destination = event.relatedTarget;
        if (destination && widget.root.contains(destination)) return;  // moving within a fraction group
        if (!widget.complete()) return;
        submit(input.id, widget.raw(), destination);
      });
    });

    function applyState(saved) {
      if (!saved || !saved.inputs) return;
      inputs.forEach(input => {
        const s = saved.inputs[input.id];
        if (!s) return;
        state.inputs[input.id] = Object.assign(state.inputs[input.id], s);
        if (s.value !== null && s.value !== undefined && input.type !== 'choice') widgets[input.id].set(s.value);
        if (s.status === 'resolved' || s.status === 'revealed' || s.status === 'retry') {
          lastSignature[input.id] = JSON.stringify(s.value);
        }
      });
      state.pending = saved.pending || null;
      state.question_done = Boolean(saved.question_done);
      showFeedback(saved.feedback || null);
    }

    applyState(opts.state);
    refresh();

    return {
      state: () => JSON.parse(JSON.stringify(state)),
      focus: () => { if (state.pending || state.question_done) nextButton.focus(); else focusNext(); },
      complete: () => !state.pending && !state.question_done && unresolved().length === 0,
    };
  }

  global.GPRenderer = { renderQuestion: renderQuestion, answerText: answerText, sentenceLines: sentenceLines };
})(window);
