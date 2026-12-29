# MX Learning — Guided Practice (GP)

Final developer handoff · Release 1 · 20 December 2026

## 1. Integration and scope

Implement GP as a fourth unit item alongside videos, quizzes and interactions. Start by tracing the existing Flask routes, authorization, unit items, Fine-Tune Assignment, student assignments and Recent Submissions. Reuse their conventions. Keep GP content, attempts and validation in dedicated PostgreSQL tables. Preserve all existing activity workflows and the legacy question bank.

- Generate a stable, unique code at upload (draft): `GP-` plus a 4-digit zero-padded sequence such as `GP-0001`, never reused. Uploaded GPs appear on a GP list page. Following the quiz flow, the admin adds a published GP to any unit from that list; its code is appended to the end of `a_unit.au_content` and can then be reordered or moved with the existing unit tools. Assign through **Admin → Fine-Tune Assignment**.
- Student surface: `/student-new` only (roles `student_new` and `new`). The legacy `/studenthome` ignores GP items.
- An assigned GP makes its unit visible on `/student-new`, like a quiz. The unit progress bar and the remaining-work stat stay quiz-only. GP activity does not touch the correct-answer streak. Each GP launch increments `my_work_list.views`, like a quiz.
- Launch URL: `/gp/execute?gp=GP-0001`. The student is taken from the session (`current_user`); no user ID appears in the URL. The server enforces role, an `assigned` work-list row for that GP and an incomplete attempt, including on direct links.
- Admin GP authoring, preview, publishing and inspection are restricted to the `admin_new` role.
- AI generates complete GP files externally. Rendering, grading, hints and solutions require no runtime LLM calls.
- Deliver database migrations, application changes, a versioned JSON Schema, an importable example and automated tests. Adapt proposed names below to the repository.

### Technical conventions

- Migration: hand-written `migrations/gp_tables.sql` (`BEGIN`/`COMMIT`, `prod.` schema, `IF NOT EXISTS`), following `migrations/question_upload_jobs.sql`. No Alembic.
- Models: JSONB via `db.JSON().with_variant(JSONB, 'postgresql')` so in-memory SQLite unittest tests run.
- Validation: `jsonschema` (already a dependency) for structure, plus Python semantic checks for IDs, placements, coordinates and answer formats. SVG sanitizer: hand-written allowlist parser on stdlib `xml.etree`; anything not allowlisted is rejected. No new dependency.
- Arithmetic: Python `fractions.Fraction` and `decimal` on the server.
- Files: schema `static/schemas/gp-1.0.schema.json`; example `Client/GP_EXAMPLE.json`; authoring spec `Client/GP_AUTHORING.md`.
- Tests: Python `unittest` and Node JS tests for client input and deduplication logic, like the existing `tests/*.js`.

## 2. Admin authoring and publishing

1. Upload one complete JSON document (no unit is chosen at upload). Provide a single-page editor modelled on the bulk question edit screen:
   - A header card with `title` and `schema_version`.
   - One card per question with its JSON in a CodeMirror 5 box (CDN, no build step), syntax highlighting and pretty printing, and a live render below it using the real GP renderer in preview mode. The render is answerable with hint, retry and solution behaviour, and nothing is persisted. It re-renders on **Apply** after client-side JSON parsing.
   - A drag handle to reorder questions (Sortable), plus **Add question** and **Delete question**.
   - A **Full JSON** toggle to view or paste the entire document.
2. Support editing question order, wording, visuals, fields, answers, feedback and solutions on that page. Validate on import and save. Show errors on the offending card by question and JSON path, for example `Q02 › inputs[1].answers[0]`. Preserve edits on failure. **Save draft** validates and saves the whole document atomically.
3. Preview the student experience with the same renderer and validation behaviour in an isolated preview. Preview activity must never create student records.
4. Publish explicitly. Each publication creates an immutable JSONB snapshot under the same GP code. Editing a published GP creates a draft. **Discard draft** reverts the editor to the latest published version. A never-published GP can be deleted. A published GP cannot be deleted or unpublished; it can be removed from a unit, which leaves existing work-list rows and attempts untouched (Fine-Tune repair flags them as `item_not_in_unit`).
5. Pin each attempt to the latest published version at its first student launch. Preserve its content and grading rules through completion. A student has at most one current attempt per GP. Fine-Tune status changes never create a new attempt:
   - `assigned`: the GP appears in Assignments; launch creates the attempt the first time or resumes it. A completed attempt is never shown as active.
   - `future` / `expired`: hidden from the student and direct URLs are blocked. An in-progress attempt is frozen and resumes if set back to `assigned`.
   - `done` set manually on an unfinished GP: hidden from the student; the attempt stays incomplete and does not appear on Recent Submissions.
   - Student completion sets `my_work_list.status = 'done'` and leaves `score` and `incorrect` empty.
   - A fresh opportunity comes only from the explicit **↺ Reset** button on the GP row in Fine-Tune (shown once the student has an attempt). After confirmation it closes the current attempt (in progress or completed) and sets the GP back to Assigned. All history is kept and listed on the attempt page; Recent Submissions no longer shows the GP; the next launch starts a new attempt pinned to the latest published version.

## 3. Student experience

Open a dedicated full page in the same tab. Show only **← Back**, the title, **Question 3 of 10**, the current exercise and relevant feedback or controls. Use legible typography (a larger base font), generous whitespace, restrained colours and clear keyboard focus. Centre the question vertically and horizontally in the space below the header on desktop; tall questions grow downwards. Keep authored line breaks (`\n`) so multi-line text shows one line per line. Avoid decorative panels, distracting animation and unrelated navigation.

- Present one question at a time in order. No skipping or revisiting. Resolve every logical answer before advancing.
- When a question's answers are all resolved, show the ✓ or answer feedback and keep the question on screen; the student clicks **Next** to move to the next question (no automatic jump).
- Save after each check and navigation transition. Restore the active question, entered and resolved values, retry allowance and feedback on resume or refresh.
- Back and browser Back return to `/student-new` (a fresh server render) with the scroll position restored from `sessionStorage`. Restore only the scroll position, not unit collapse state. Use the same mechanism for all same-tab launches (GP and quiz). Do not prompt when saved. Finish pending saves before leaving when possible. On save failure, keep the response available for retry.
- Server state is authoritative. If the same attempt is open in two tabs, a stale tab's submission gets `409` and the page reloads to the current state.
- Show **Not Started** or **In Progress [3 of 10]** on Assignments. Use the current question number for the in-progress display to match the header. Counts are questions, not logical answers. Students see no scores, percentages or performance classifications.
- On final resolution, wait for any required **Next** acknowledgement. Persist completion, display **✓Thanks for completing the Practice Session!** for two seconds, then automatically return to the restored assignment list. Show the message and start the return only after the server confirms completion. If the final save fails, stay on the page with a **Retry** button.
- Remove the completed assignment from the active list. On Recent Submissions, change the heading to cover both quizzes and GPs, and show **Complete** across the Score and Incorrect columns for a GP, with no reset or retake button. Students cannot reopen, review or restart a completed attempt, including by browser history or direct URL.

## 4. Input and feedback rules

A logical answer is one independently graded response, even when displayed as several boxes. Each question checks its answers in one of two ways:

- **Check at the end** (default). Every unresolved box is editable in any order. Tab and leaving a box never check anything. **Next** stays disabled until every box is filled and every choice is selected; pressing it (or Enter when all are filled) checks all unresolved answers together.
- **Guided steps** (questions with `steps`, for step-by-step work such as long division). The player asks one step's question at a time inside the highlighted checklist line (on phones, only that line is shown) and points an arrow at its box. The step is checked as soon as every digit is typed or a choice is selected; an answer with too few digits is checked with Enter or by leaving the box (a **Check** button appears only for fraction, mixed, decimal and percent answers). Hints, shown answers and **Got it** appear directly under that question, and "Correct!" beside the question just answered. Later boxes stay hidden, and their questions are not sent to the student until reached. **Next** appears after the last step.

Guided steps give three tries. The first wrong answer shows its hint and the second shows the stronger `second_hint`; each clears the box, and repeating the same wrong answer counts as a new try. The third fills in the answer with its worked solution and waits for **Got it**. Guided questions report completion and the number of answers shown, never a score. The table below describes check-at-the-end questions; formatting guidance applies to both.

| Event | Required behaviour |
|---|---|
| Any checked answer empty, incomplete, malformed or outside permitted input constraints | Check nothing and consume no attempt. Give guidance for each such box, including for a zero denominator. |
| Correct first answer | Save as independent and lock with ✓. |
| First valid incorrect answer | Save the response, highlight the box and show the first matching hint or the default hint. Allow one retry of that box. |
| Unchanged incorrect value on retry | Consume no attempt; ask the student to change it. |
| Correct retry | Save as assisted and lock with ✓. |
| Second valid incorrect answer | Save as incorrect, reveal and lock the answer and show its worked solution. |
| All answers resolved | Show **Next**; the click moves to the next question or completes the GP. |

- Use one feedback panel below the question. Each box needing attention gets a small numbered badge (1, 2, …), and the panel lists the matching numbered hints, guidance or revealed answers, so feedback is tied to its box even for boxes on diagrams. Announce feedback accessibly (box names are read out) and clear stale feedback on advance. Use text or icons alongside colour.
- A wrong choice stays marked and disabled during its retry. Correct and revealed answers stay visible and locked.
- Store hint rules, default hints and worked solutions inside each question. Match ordered, allowlisted conditions against the normalized value of that input only (no cross-input conditions). The first match wins; otherwise show `default_hint`. No executable expressions or shared feedback library.
- Each hint has exactly one condition key plus `code` and `message`, for example `{"equals": 72, "code": "HALF", "message": "…"}`. Allowed conditions in schema 1.0:

| Condition | Matches when the submitted value… |
|---|---|
| `equals: v` | is value-equal after normalization (2/4 equals 1/2; 0.5 equals 1/2) |
| `equals_exact: "2/4"` | is in the same written form |
| `any_of: [v1, v2, …]` | is value-equal to any listed value |
| `between: {min, max}` | lies in the inclusive range (rational arithmetic) |
| `not_simplest: true` | is equivalent to an accepted answer but not in simplest form (simplest-form mode only) |
| `sign_error: true` | equals the negation of an accepted answer |

For `choice` inputs only `equals: "<option id>"` and `any_of: ["<option id>", …]` are valid; the validator rejects the other conditions.

## 5. Rendering and validation

Use one generic renderer across grades and topics. Support static text and LaTeX, inline placeholders such as `{{total}}` and HTML inputs over embedded SVG. A question may combine both placements.

- LaTeX uses KaTeX with `$…$` and `$$…$$` delimiters in the instruction, content lines, input labels, hint messages and solutions. SVG text is plain text and never contains LaTeX.
- `{{input_id}}` placeholders are allowed only in content lines and must sit outside math delimiters. Each input must appear exactly once, either as a content placeholder or with an overlay, never both and never neither.

- **Embedded SVG only.** Store diagrams and simple illustrations in the GP JSON. Support local reusable shapes via SVG defs and use. No raster images, Base64 assets, external image URLs or separate image storage.
- Sanitize SVG on the server before preview or publication. Allowlist safe elements and attributes. At a minimum, the element allowlist must support graphs, tables, number lines and illustrations: `svg`, `g`, `defs`, `use`, `symbol`, `marker` (axis arrows), `pattern`, `clipPath`, `linearGradient`/`radialGradient`/`stop`, `line`, `polyline`, `polygon`, `rect`, `circle`, `ellipse`, `path`, `text`, `tspan`, `title`, `desc`. Reject scripts, event handlers, foreign objects, external references and unsafe styles. Restrict references to local IDs and scope IDs per diagram. Render text and math without executing imported markup.
- Position overlays using the SVG viewBox. Use x and y as top-left coordinates and width and height in the same units. Scale the graphic and fields together with pure scaling, including on small screens. The validator warns when the viewBox width exceeds 400 units; authors keep diagrams small. Maintain alignment on resize and provide accessible field labels and diagram descriptions.
- Support signed integers, decimals, equivalent fractions, simplest-form fractions, mixed numbers, percentages, single-select choices (buttons or SVG regions), multiple acceptable answers and configurable absolute tolerance. Use decimal or rational arithmetic. For example, accept 2/4 for 1/2 in equivalent mode. In simplest-form mode 2/4 is a valid submission but mathematically fails the requested form.
- Display fractions as stacked boxes, mixed numbers with an adjacent whole-number box and percentages with a fixed % suffix. Store percentages in displayed units, so 25 means 25%.
- Answer types and validity (invalid input consumes no attempt):

| Type | Rules |
|---|---|
| `integer` | Optional sign and digits only. `07` is valid; `7.0` is invalid. |
| `decimal` | `0.5`, `.5` and `-1.25` are valid; commas and spaces are invalid. Compared numerically with an optional absolute `tolerance`. A typed fraction such as `1/2` is invalid with guidance. |
| `fraction` | Mode `equivalent` (default) or `simplest`. A zero denominator gives guidance. In equivalent mode 2/4 matches 1/2; in simplest mode 2/4 consumes an attempt and is incorrect. A negative value is allowed only through the numerator's sign. Improper fractions are allowed unless `proper: true`. |
| `mixed` | Whole-number box plus numerator and denominator boxes. The whole number must be at least 1, and the fractional part must be proper; otherwise guidance is shown. Compared by value. |
| `percent` | Decimal rules plus an optional tolerance, in displayed units. |
| `choice` | Single select from 2–6 `options`, each `{id, label}` where `label` may contain text or LaTeX. `answers` lists the correct option IDs. Options appear either as a button group (placement is an inline `{{id}}` placeholder) or as clickable diagram regions (each option has a `region: {x, y, width, height}` in viewBox units, and the regions together count as the input's placement). Regions are transparent, focusable buttons over the SVG, named by the option `label` for screen readers. Nothing is outlined before the student clicks (no hover outline and no automatic focus on an option); a region's boundary appears only once it has been clicked (wrong, correct or revealed), and keyboard users still get a focus ring. They must lie within the viewBox and require a `visual`; overlapping regions produce a validator warning. A wrong first choice stays marked and disabled during the retry. Use at least 3 options so the retry isn't a forced guess; the validator warns at 2 options except for true/false. |
- Treat a complete fraction or mixed number as one logical answer. Moving within the group never submits. Submit on Enter or group exit only when complete. Share one retry and one outcome across the group. Use independent integers for single missing numerators or denominators.
- Grade server-side. Send students only the current public content and feedback earned at that step. Keep private rules, keys and unrevealed solutions off the client.

## 6. Example authoring JSON

The authoritative contract is [`static/schemas/gp-1.0.schema.json`](static/schemas/gp-1.0.schema.json), [`Client/GP_EXAMPLE.json`](Client/GP_EXAMPLE.json) and [`Client/GP_AUTHORING.md`](Client/GP_AUTHORING.md), which also defines the upload API. The snippet below is illustrative.

Proposed data contract for a triangle above a rectangle. The first two answers are overlays. The last is inline. Each is checked independently.

```json
{
  "schema_version": "1.0",
  "title": "Area of composite shapes",
  "questions": [{
    "id": "Q01",
    "instruction": "Write each area inside its shape. Then add the areas.",
    "visual": {
      "description": "A triangle of height 6 cm shares its 12 cm base with a rectangle of height 5 cm.",
      "svg": "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 360 285'><path d='M30 135 L150 15 L270 135 V235 H30 Z' fill='none' stroke='black' stroke-width='2'/><path d='M30 135 H270' stroke='black' stroke-dasharray='5 4'/><path d='M150 15 H290 M270 135 H290 M270 235 H290 M285 15 V235' stroke='gray' fill='none'/><text x='295' y='82'>6 cm</text><text x='295' y='190'>5 cm</text><text x='128' y='260'>12 cm</text><text x='171' y='107'>cm²</text><text x='171' y='192'>cm²</text></svg>"
    },
    "content": ["Total area = {{total}} cm²"],
    "inputs": [
      {
        "id": "triangle", "label": "Triangle area", "type": "integer",
        "overlay": {"x": 100, "y": 84, "width": 62, "height": 34},
        "answers": [36],
        "hints": [{"equals": 72, "code": "HALF", "message": "A triangle covers half the matching rectangle."}],
        "default_hint": "Use the 12 cm base and the 6 cm perpendicular height.",
        "solution": "12 × 6 ÷ 2 = 36 cm²."
      },
      {
        "id": "rectangle", "label": "Rectangle area", "type": "integer",
        "overlay": {"x": 100, "y": 169, "width": 62, "height": 34},
        "answers": [60],
        "default_hint": "Multiply the width by the height of the lower part.",
        "solution": "12 × 5 = 60 cm²."
      },
      {
        "id": "total", "label": "Total area", "type": "integer",
        "answers": [96],
        "default_hint": "Add the two areas you found.",
        "solution": "36 + 60 = 96 cm²."
      }
    ]
  }]
}
```

Reject empty exercises, duplicate IDs within their scope, missing or duplicated placements, invalid coordinates, unsupported types, invalid answer formats and missing default hints or solutions. Require one placement per logical answer. Keep the application-owned code, unit association and publication version separate from the portable authoring document.

## 7. Persistence and admin access

| Proposed table | Responsibility |
|---|---|
| `gp_exercises` | Stable code, editable draft and published version reference (unit membership lives in `a_unit.au_content`, as for quizzes) |
| `gp_versions` | Immutable self-contained JSONB snapshot, version and publication metadata |
| `gp_attempts` | Assignment, student, pinned version, progress, active field, pending feedback, timestamps and completion |
| `gp_responses` | Logical answer ID, question ID, submitted value per try, mistake code, feedback shown, outcome and timestamps |

Persist response and state changes atomically. Use unique submission IDs and server checks to prevent double counting, skipped questions or extra retries. Retain original wrong responses separately from revealed answers.

Admin can inspect all attempt details, elapsed time, feedback and history. Show independent, assisted and incorrect counts and percentages using resolved logical answers as the denominator. Show progress separately and no percentage before the first resolution. No weighted score. Guided questions are left out of these percentages; show `2 of 45 guided answers shown` instead.

- Fine-Tune lists GP rows with type `gp` and their own icon. The Score column shows a summary such as `I 5 · A 2 · X 1 (of 8 resolved)` with percentages. The Incorrect column shows progress, such as `Q3 of 10`, or `Completed`. The row's link opens the admin preview of the pinned version, not the student page.
- An attempt detail page at `/gp/admin/attempts?student=<id>&gp=<code>` lists all attempts, newest first, with version, started and completed times and elapsed time. Under each question it shows every logical answer, and for each try: the value, mistake code, hint shown, outcome and timestamps. The revealed answer appears separately from wrong responses.
- Elapsed time is wall-clock time from first launch to completion (or last activity).

## 8. Acceptance checks

- Import, edit, preview and publish. Reject unsafe SVG and malformed input references. Verify preview creates no student attempts.
- Test a guided long division sequence and a free-order composite shape. Verify alignment on desktop and mobile.
- Test grouped input transitions, invalid formatting, equivalent and simplified fractions, targeted and fallback hints, and retry blocking in check-at-the-end questions.
- Refresh during retry and disclosure. Confirm no lost attempts or bypassed Next. Test Back, restored list position, two-second completion return and blocked reopening.
- Publish a revision mid-attempt. Verify original content on resume and preserved history. Verify one outcome of each kind yields three equal shares.
- Verify the Fine-Tune status rules, session-derived identity (another student's direct URL is blocked) and that only `admin_new` can author.
- Regression-test existing videos, quizzes, interactions and assignment flows, including quiz Back scroll restoration.

- Test `choice` inputs as buttons and as SVG regions: keyboard selection, a wrong option disabled during retry, region alignment on resize and region validation.

## 9. Authoring skill `/mx-create-gp`

A repository skill (`.github/skills/mx-create-gp/SKILL.md`) takes learning objectives plus optional custom instructions, generates exactly 10 questions, validates them locally against `gp-1.0.schema.json`, `GP_AUTHORING.md` and `GP_EXAMPLE.json`, and uploads the GP as a **draft** to `/gp/list` for review and editing. It never publishes. Its helper `gp_tool.py` (`check`, `preview`, `upload`) runs the server's own validator and grader locally, writes an overlay preview, and uploads with `MX_APP_URL` and `MX_GP_UPLOAD_TOKEN`; drafts are written to the git-ignored `gp_drafts/` folder. Instructions given at invocation override these defaults:

- **Engaging visuals:** use SVG generously, so most questions have a diagram with inputs or choice regions placed on it. Diagram kinds include, but are not limited to, graphs (coordinate planes, bar, line and pie charts), tables, number lines, area and bar models, grids, geometric shapes and simple illustrations of real situations.
- **Concept over calculation:** each question tests conceptual understanding, with simple arithmetic.
- **Many angles:** approach each objective from at least 2–3 directions, such as working forward or backward, finding the error, comparing, reading a diagram, or applying it to a real situation.
- **Exam-style asks:** every question asks for a concrete answer ("Find…", "Which step is wrong?", "Select the diagram that…"). Never ask the student to explain.
- **Variety:** no two consecutive questions share the same task style or answer type. Mix inline inputs, overlays, choice buttons and SVG regions.
- **Quality:** every input has a targeted hint for a likely misconception, a `default_hint` and a worked `solution`. Recompute every answer from its solution before upload.

Deferred scope includes unpublishing, text answers, algebraic equivalence, cross-input validation, advanced dashboards, trend reports and automated revision assignments.
