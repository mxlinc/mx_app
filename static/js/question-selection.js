// Shared question selection + Create Quiz / Add to Quiz / Generate Sheet / Delete actions.
// Markup lives in templates/_question_selection.html.
//
// QuestionSelection.init({
//     notify(message, isError),   // show a message to the user
//     onChange(count),            // selection changed (sync page checkboxes / select-all)
//     onDone(action),             // after a successful create/add/delete — reload the page's data
// })
(function () {
    const selected = new Set();
    let opts = { notify: () => {}, onChange: () => {}, onDone: () => {} };

    const $ = id => document.getElementById(id);

    function changed() {
        const count = selected.size;
        $('qsBar').classList.toggle('show', count > 0);
        $('qsCount').textContent = count;
        opts.onChange(count);
    }

    function set(id, on) {
        id = Number(id);
        if (on) selected.add(id); else selected.delete(id);
        changed();
    }

    function setMany(ids, on) {
        ids.forEach(id => { id = Number(id); if (on) selected.add(id); else selected.delete(id); });
        changed();
    }

    function clear() {
        selected.clear();
        changed();
    }

    function requireSelection() {
        if (selected.size === 0) {
            opts.notify('Please select at least one question', true);
            return false;
        }
        return true;
    }

    function openModal(id) { $(id).classList.add('show'); }

    function closeModal(modal) {
        modal.classList.remove('show');
        const form = modal.querySelector('form');
        if (form) form.reset();
    }

    async function postJson(url, data) {
        const resp = await fetch(url, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(data),
        });
        return resp.json().catch(() => ({ ok: false, error: `HTTP ${resp.status}` }));
    }

    async function submitWithButton(form, busyText, work) {
        const btn = form.querySelector('button[type="submit"]');
        const original = btn.textContent;
        btn.textContent = busyText;
        btn.disabled = true;
        try {
            await work();
        } finally {
            btn.textContent = original;
            btn.disabled = false;
        }
    }

    function finish(action, message) {
        opts.notify(message, false);
        clear();
        opts.onDone(action);
    }

    function openCreateQuiz() {
        if (!requireSelection()) return;
        $('qsCreateQuizInfo').textContent = `Creating quiz with ${selected.size} question(s)`;
        openModal('qsCreateQuizModal');
        $('qsQuizTitle').focus();
    }

    function openAddToQuiz() {
        if (!requireSelection()) return;
        $('qsAddToQuizInfo').textContent =
            `Adding ${selected.size} question(s) to the beginning of the quiz`;
        openModal('qsAddToQuizModal');
        $('qsTargetQuizId').focus();
    }

    function submitCreateQuiz(event) {
        event.preventDefault();
        const form = event.target;
        const title = $('qsQuizTitle').value.trim();
        if (!title) { opts.notify('Quiz title is required', true); return; }

        const data = {
            title,
            description: $('qsQuizDescription').value.trim(),
            topic: $('qsQuizTopic').value.trim(),
            subtopic: $('qsQuizSubtopic').value.trim(),
            level: $('qsQuizLevel').value,
            propagate: $('qsPropagate').checked,
            question_ids: Array.from(selected),
        };

        submitWithButton(form, 'Creating...', async () => {
            try {
                const result = await postJson('/quiz/api/create-quiz', data);
                if (!result.ok) { opts.notify(result.error || 'Failed to create quiz', true); return; }
                closeModal($('qsCreateQuizModal'));
                finish('create', `Quiz "${title}" created!`);
            } catch (err) {
                console.error('Create quiz failed:', err);
                opts.notify('Failed to create quiz. Please try again.', true);
            }
        });
    }

    function submitAddToQuiz(event) {
        event.preventDefault();
        const form = event.target;
        const quizId = parseInt($('qsTargetQuizId').value.trim(), 10);
        if (!quizId) { opts.notify('Quiz ID is required', true); return; }

        submitWithButton(form, 'Adding...', async () => {
            try {
                const result = await postJson('/quiz/api/add-questions', {
                    quiz_id: quizId,
                    question_ids: Array.from(selected),
                });
                if (!result.ok) { opts.notify(result.error || 'Failed to add questions to quiz', true); return; }
                closeModal($('qsAddToQuizModal'));
                finish('add', result.message || 'Questions added to quiz!');
            } catch (err) {
                console.error('Add to quiz failed:', err);
                opts.notify('Failed to add questions to quiz. Please try again.', true);
            }
        });
    }

    function generateSheet() {
        if (!requireSelection()) return;
        window.location.href = `/question/generate-sheet?ids=${Array.from(selected).join(',')}`;
    }

    async function deleteSelected() {
        if (!requireSelection()) return;
        const count = selected.size;
        const message = count === 1
            ? 'Are you sure you want to delete this question? This action cannot be undone.'
            : `Are you sure you want to delete ${count} questions? This action cannot be undone.`;
        if (!confirm(message)) return;

        const btn = $('qsDeleteBtn');
        btn.disabled = true;
        try {
            const result = await postJson('/question/api/delete', { question_ids: Array.from(selected) });
            if (result.ok) {
                finish('delete', `Successfully deleted ${result.deleted_count} question(s)`);
            } else {
                $('qsDeleteWarnMsg').textContent = result.error || 'Failed to delete questions';
                openModal('qsDeleteWarnModal');
            }
        } catch (err) {
            console.error('Delete failed:', err);
            opts.notify('Failed to delete questions. Please try again.', true);
        } finally {
            btn.disabled = false;
        }
    }

    function init(options) {
        opts = Object.assign(opts, options || {});

        $('qsCreateQuizBtn').addEventListener('click', openCreateQuiz);
        $('qsAddToQuizBtn').addEventListener('click', openAddToQuiz);
        $('qsDeleteBtn').addEventListener('click', deleteSelected);
        const sheetBtn = $('qsGenerateSheetBtn');
        if (sheetBtn) sheetBtn.addEventListener('click', generateSheet);

        $('qsCreateQuizForm').addEventListener('submit', submitCreateQuiz);
        $('qsAddToQuizForm').addEventListener('submit', submitAddToQuiz);

        document.querySelectorAll('.qs-modal [data-qs-close]').forEach(el => {
            el.addEventListener('click', () => closeModal(el.closest('.qs-modal')));
        });
        document.addEventListener('keydown', e => {
            if (e.key !== 'Escape') return;
            document.querySelectorAll('.qs-modal.show').forEach(closeModal);
        });

        changed();
    }

    window.QuestionSelection = {
        init,
        set,
        setMany,
        clear,
        has: id => selected.has(Number(id)),
        ids: () => Array.from(selected),
        get size() { return selected.size; },
    };
})();
