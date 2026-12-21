/* Student GP player: one question at a time, server-saved after every submission. */
(function () {
  'use strict';

  const BACK_URL = window.GP_BACK_URL;
  const main = document.getElementById('gp-main');
  const counter = document.getElementById('gp-counter');
  let page = window.GP_PLAY;
  let rev = page.rev;
  let lastPayload = null;
  let inflight = Promise.resolve();
  let pendingCount = 0;

  function uuid() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, c => {
      const r = Math.random() * 16 | 0;
      return (c === 'x' ? r : (r & 0x3 | 0x8)).toString(16);
    });
  }

  function goBack() {
    // Replace so browser history does not lead back into a finished or left practice.
    window.location.replace(BACK_URL);
  }

  async function post(url, body) {
    pendingCount += 1;
    const request = (async () => {
      let response;
      try {
        response = await fetch(url, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(Object.assign({ gp: page.code, rev: rev }, body)),
        });
      } catch (err) {
        throw new Error('Could not save. Check your connection and try again.');
      }
      let data = {};
      try { data = await response.json(); } catch (e) { /* handled below */ }
      if (response.status === 409 || data.reload) {
        window.location.reload();
        await new Promise(() => {});  // never resolves; the page is reloading
      }
      if (!response.ok || !data.ok) throw new Error(data.error || 'Could not save. Try again.');
      rev = data.rev;
      lastPayload = data;
      return data;
    })();
    inflight = request.catch(() => {}).finally(() => { pendingCount -= 1; });
    return request;
  }

  async function check(entries) {
    const answers = {};
    entries.forEach(entry => { answers[entry.input.id] = entry.raw; });
    const data = await post('/gp/api/play/check', {
      question_id: page.question.id, answers: answers, submission_id: uuid(),
    });
    return data.result;
  }

  async function acknowledge() {
    await post('/gp/api/play/next', {});
  }

  function finish() {
    main.innerHTML = '';
    const thanks = document.createElement('div');
    thanks.className = 'gp-thanks';
    thanks.setAttribute('role', 'status');
    thanks.textContent = '✓Thanks for completing the Practice Session!';
    main.appendChild(thanks);
    setTimeout(goBack, 2000);
  }

  function onQuestionComplete() {
    const payload = lastPayload;
    lastPayload = null;
    if (!payload) return;
    if (payload.completed) { finish(); return; }
    if (payload.next) {
      page = payload.next;
      rev = page.rev;
      show();
    }
  }

  function show() {
    counter.textContent = `Question ${page.index + 1} of ${page.total}`;
    const view = GPRenderer.renderQuestion(main, page.question, {
      svg: page.svg, state: page.state, check: check, acknowledge: acknowledge, onComplete: onQuestionComplete,
    });
    window.scrollTo(0, 0);
    view.focus();
  }

  // Back: let any save in flight finish first, then return to the assignment list.
  document.getElementById('gp-back').addEventListener('click', async event => {
    event.preventDefault();
    if (pendingCount) await Promise.race([inflight, new Promise(resolve => setTimeout(resolve, 4000))]);
    goBack();
  });

  // A page restored from the back/forward cache may be stale (for example, already completed).
  window.addEventListener('pageshow', event => { if (event.persisted) window.location.reload(); });

  show();
})();
