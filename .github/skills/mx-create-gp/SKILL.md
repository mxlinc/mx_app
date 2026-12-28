---
name: mx-create-gp
description: Generate a 10-question Guided Practice (GP) from learning objectives and optional custom instructions, validate it locally, and upload it as a draft to /gp/list for admin review, editing and publishing. Use when the user invokes /mx-create-gp or asks to create or author a GP.
---

# /mx-create-gp — author and upload a Guided Practice

Turn learning objectives into one complete, valid GP document (schema 1.0) with **exactly 10
questions**, check it with the repository's own validator and grader, and upload it as a
**draft**. Never publish and never assign: an admin reviews and publishes on `/gp/list`.

## Inputs

- **Learning objectives** (required). Ask for them if missing.
- **Custom instructions** (optional): grade or level, context or theme, answer types to use or
  avoid, guided steps or check at the end, number of diagrams, difficulty curve, and so on.
- **Title** (optional). Otherwise derive a short title from the objectives.

## Default authoring rules (custom instructions override any of these)

When an instruction conflicts with a default, follow the instruction for this run only.

1. **Engaging visuals.** Use SVG generously, so most questions have a diagram with inputs or
   choice regions placed on it. Diagram kinds include, but are not limited to, graphs
   (coordinate planes, bar, line and pie charts), tables, number lines, area and bar models,
   grids, geometric shapes and simple illustrations of real situations.
2. **Concept over calculation.** Each question tests conceptual understanding; keep the
   arithmetic light so the idea is the hard part.
3. **Many angles.** Approach each objective from at least 2–3 directions: working forward,
   working backward, finding the error, comparing, reading a diagram, applying it to a real
   situation, choosing the representation that matches.
4. **Exam-style asks.** Every question asks for a concrete answer ("Find…", "Which step is
   wrong?", "Select the diagram that…"). Never ask the student to explain or describe.
5. **Variety.** No two consecutive questions share the same task style, and no two
   consecutive questions use the same set of answer types (compare the full set, so
   "integer + choice" followed by "fraction" is fine; "fraction" followed by "fraction" is
   not). Mix inline inputs, overlays on diagrams, choice buttons and clickable SVG regions.
6. **Quality feedback.** Every input has at least one targeted hint for a likely
   misconception (with a meaningful `code`), a `default_hint` that nudges without giving the
   answer, and a short worked `solution`.

## Contract — read before writing

Read these files first and follow them exactly; they are the source of truth:

- `Client/GP_AUTHORING.md` — structure, input types, placement, hints, LaTeX and SVG rules.
- `Client/GP_EXAMPLE.json` — a valid example of every input type and placement.
- `static/schemas/gp-1.0.schema.json` — the JSON Schema.

Key rules that are easy to get wrong:

- Each input is placed **exactly once**: a `{{id}}` placeholder in a `content` line, a
  fraction part `{{4/id}}` or `{{id/15}}` (integer inputs), an `overlay` on the diagram, or
  `region`s on every option of a `choice`.
- **The input goes where the number is missing — that is the point of the interactivity.**
  Never draw a blank (`□`, `\square`, `\Box`, `___`) and then ask "the missing number is
  {{id}}" in a separate box. Instead write `2 × {{x}} = 12`, `$\dfrac{2}{3} =$ {{4/den}}`,
  `$\dfrac{2}{3} =$ {{num/15}}`, or overlay the box on the gap in the diagram. Use `\dfrac`
  beside an input fraction so both fractions are the same size. `check` warns about drawn blanks.
- Placeholders go only in `content`, never inside `$…$`.
- In JSON strings, LaTeX backslashes are doubled: `"$\\frac{3}{4}$"`.
- `fraction` answers are `"n/d"` strings, `mixed` answers are `"w n/d"` strings, `choice`
  answers are option IDs, and `percent` answers are in displayed units (`25` means 25%).
- `choice` needs 3–6 options (2 only for true/false); options are either all regions or all
  buttons.
- Each hint has exactly **one** condition (`equals`, `equals_exact`, `any_of`, `between`,
  `not_simplest`, `sign_error`) plus `code` and `message`. A hint must never match a correct
  answer, and the first matching hint wins, so put narrow conditions (`equals`) before broad
  ones (`between`). For fractions, `between` takes fraction strings:
  `{"between": {"min": "0/1", "max": "1/2"}, …}`.
- `fraction` inputs accept any equivalent fraction in the default mode. To require a specific
  denominator ("write it in twelfths"), print the denominator in the text or diagram and ask
  for the numerator in an `integer` input instead.
- Choose how each question is checked: at the end (the default) for independent answers, or with
  guided `steps` when each box builds on the previous one. Read "Guided steps" in
  `GP_AUTHORING.md` first.
- **Long division: generate it, never write it by hand.** Run
  `gp_tool.py long-division gp_drafts\<slug>.json 36/2 72/3 … --title "…"`, then continue from
  step 3 of the workflow with `--expect-questions N`. A guided GP practises one procedure, so the
  10-question count and the variety rules do not apply to it. For another repeated procedure
  (such as 2-digit by 2-digit multiplication), propose adding a generator to `gp/generators.py`.
- Set each question's `objective` to the full text of the objective it targets, exactly as
  listed in the top-level `objectives`.
- LaTeX may use any command KaTeX supports (for example `\frac`, `\times`, `\square`).
- Multi-line text: put each line in its own `content` entry, or use `\n` inside `instruction`,
  hints and solutions. Students see one line per line, so never cram several steps into one line.

## SVG craft

- One self-contained `<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 W H'>` per
  question. Keep `W` ≤ 400 so the diagram stays legible on phones.
- Allowed elements only (see `GP_AUTHORING.md`). Use presentation attributes such as `fill`,
  `stroke`, `font-size` and `text-anchor`; `style` attributes, scripts, images, external URLs
  and `data:` URLs are rejected. References must be local (`url(#id)`, `href='#id'`).
- Use single quotes for SVG attributes so the JSON string needs no escaping.
- SVG text is plain text, never LaTeX. Use `×`, `÷`, `−` and `²` characters instead.
- Plan coordinates on paper first. Overlay box sizes in viewBox units: one digit at least
  26 × 32; two or three digits about 56 × 34; a stacked `fraction` about 50 × 64; a `mixed`
  number about 90 × 64. Overlay boxes sit in empty space and must not cover labels or lines.
  Choice `region`s are the opposite: each region should cover the thing the student clicks
  (a point and its letter, a table row, a bar), and regions must not overlap.
- For digit columns (long division, place value), use `font-family='monospace'` and place
  each digit with its own `<text>` at a fixed x so overlays line up.
- Give every diagram a `visual.description` that lets a screen-reader user answer the
  question: describe what is drawn, including visible labels and values, but never state an
  answer the diagram does not already show.

## Workflow

1. **Plan.** Map the 10 questions to the objectives: for each, note the objective, the task
   style (forward, backward, find the error, compare, read the diagram, real context, …), the
   answer type(s), the placement and the misconception the hint targets. Check the variety
   and override rules before writing JSON.
2. **Write** the document to `gp_drafts/<short-slug>.json` (git-ignored; create the
   `gp_drafts` folder first if it does not exist). Question IDs are `Q01`…`Q10`; set
   `objectives` at the top level and `objective` on each question. Repository files are
   UTF-8: on Windows PowerShell 5.1 read them with `Get-Content -Encoding utf8` (or the view
   tool) so characters such as `—` and `›` are not garbled.
3. **Check** with the repository validator and grader:

   ```powershell
   .\venv\Scripts\python.exe .github\skills\mx-create-gp\gp_tool.py check gp_drafts\<slug>.json
   ```

   This runs the JSON Schema, every server-side rule, the SVG sanitizer, the 10-question
   count, and grades each authored answer as a student submission. Warnings include hints
   that can never be shown. Fix every `ERROR` and resolve warnings unless there is a clear
   reason to keep them. Repeat until it prints `OK`. To confirm a targeted hint fires for the
   mistake it is meant for, grade that value as a first try:

   ```powershell
   .\venv\Scripts\python.exe .github\skills\mx-create-gp\gp_tool.py try gp_drafts\<slug>.json Q03 as_fraction 10/8
   ```

   Values are typed as a student would: `36`, `0.6`, `10/8` for fractions, `"1 1/4"` (quoted)
   for mixed numbers, an option ID for choices.
4. **Verify the layout.** For guided steps, run `gp_tool.py play gp_drafts\<slug>.json` and work
   through it at `http://127.0.0.1:5055/play`; it uses the real student player and a temporary
   database. Otherwise run `gp_tool.py preview gp_drafts\<slug>.json`, open the
   generated `.preview.html` (use browser tools when available) and confirm that every
   overlay box sits in empty space, every choice region covers its target, and every content
   line, inline input and choice button reads correctly. Re-check after any fix.
5. **Verify the mathematics yourself.** For every input, recompute the answer from the
   question text and diagram, confirm the worked solution reaches it, and confirm each
   targeted hint describes the misconception its condition matches.
6. **Upload** (only after steps 3–5 pass):

   ```powershell
   .\venv\Scripts\python.exe .github\skills\mx-create-gp\gp_tool.py upload gp_drafts\<slug>.json
   ```

   It requires `MX_APP_URL` (for example `https://mx-app-mm.onrender.com`) and
   `MX_GP_UPLOAD_TOKEN` (a token from **Admin → Question upload tokens**, created by an
   `admin_new` user). If either is missing, stop and ask the user to set them; never print,
   store or commit the token. Re-uploading an unchanged document returns the same GP code.
   If the server reports errors, fix them, re-run `check`, and upload again (at most 2 retries).
7. **Report** to the user:
   - the GP code and the edit link printed by `upload`,
   - a table of the 10 questions: objective, task style, answer type(s), placement,
   - any warnings kept and any default rules overridden by their instructions,
   - a reminder that the GP is a draft: review and edit it on `/gp/list`, then publish and
     add it to a unit.

## Do not

- Publish, assign, or call any API other than `/api/gp-uploads`.
- Commit files in `gp_drafts/` or anything containing the token.
- Use text answers, algebraic expressions or cross-input conditions (not supported in 1.0).
