# Guided Practice (GP) authoring and upload — schema 1.0

This is the contract for GP documents and the GP upload API. It is used by human authors, the
`/mx-create-gp` skill and the server validator. Keep it in step with:

- Schema: [`static/schemas/gp-1.0.schema.json`](../static/schemas/gp-1.0.schema.json) (structure)
- Example: [`GP_EXAMPLE.json`](GP_EXAMPLE.json) (every input type, a guided question, overlays, regions)
- Product requirements: [`GP-Requirements.md`](../GP-Requirements.md)

A document is valid only if it passes the JSON Schema **and** every rule in
[Rules the schema cannot express](#rules-the-schema-cannot-express). The server enforces both.

## Document structure

```text
{ schema_version: "1.0", title, objectives?, questions: [question, …] }
question = { id, objective?, instruction, hide_instruction?, visual?, content?, inputs: [input, …], steps?: [step, …], checklist? }
step     = { ask, inputs: [input id, …], prompt?, arrow_from?: {x, y}, show?: [svg id, …] }
visual   = { description, svg }
input    = { id, label, type, answers, default_hint, solution, hints?, second_hint?, overlay?, text_size?,
             tolerance?, mode?, proper?, options? }
option   = { id, label, region? }
hint     = { <one condition>, code, message }
```

- The application assigns the GP code (`GP-0001`), unit membership and publication version.
  Never put them in the document.
- IDs (`question.id`, `input.id`, `option.id`) use letters, digits and underscores and start
  with a letter. Hint `code` values are `UPPER_SNAKE_CASE`.
- A question is checked in one of two ways:
  - **At the end** (no `steps`): the student fills every box in any order and presses **Next**;
    all answers are checked together, with numbered hints for wrong ones.
  - **Guided** (with `steps`): one step at a time, for work where each step builds on the
    previous one. See [Guided steps](#guided-steps).
- Set `hide_instruction` to `true` when the diagram already states the problem, such as a long
  division layout. Still write the `instruction`: screen readers and admin reports use it.
- `objectives` and `objective` are informational and help reviewers map questions to goals.

## Guided steps

Use `steps` for procedures such as long division or multi-digit multiplication. The player shows
one question at a time inside the highlighted line of the checklist, with an arrow to the box, checks it as soon as every digit is typed, and
then moves on. Boxes of later steps stay hidden.

| Key | Meaning |
|---|---|
| `ask` | The question for this step, for example `"How many times does 3 go into 7?"` or `"3 × 2 = ?"`. It appears under the `prompt`, so do not repeat the prompt in it. |
| `inputs` | The boxes that answer it. Usually one; use two for "write 2, carry 4". |
| `prompt` | The line of the question's `checklist` to highlight. A step without a prompt (such as writing the final answer) gets a highlighted line of its own below the checklist. The ticks restart when the prompts start again, so each round of a repeated procedure looks the same. |
| `arrow_from` | Where the arrow starts, in viewBox units. It ends at the current box. Leave it out for no arrow. |
| `show` | Ids of SVG elements that stay hidden until this step starts, such as a minus sign and its line. |
| `quiet` | For a step without a `prompt`: `true` when the diagram and arrow already make the step clear. The `ask` is then only read aloud by screen readers. |
| `skipped_note` | For a step without a `prompt`: a word beside the checklist lines this round did not need, such as `"No more digits"`. |

- Every input belongs to exactly one step, and every input needs a `second_hint`.
- **Three tries.** First wrong answer: the matching hint or `default_hint`. Second: `second_hint`,
  which should show the working ("3 × 2 = 6, and 3 × 3 = 9 is too big"). Third: the answer is
  filled in with its `solution`, and the student presses **Got it**. The box clears after each
  wrong answer, and repeating the same wrong answer counts as a new try.
- Hints and shown answers appear directly under the question they are about, and "Correct!" appears
  beside the question just answered.
- Digits typed into an overlay are spaced one per column. When the box continues a printed line, such
  as `72 ÷ 3 =`, set the input's `text_size` to that line's `font-size` so both parts match.
- `content` lines appear only during the step that uses their input. Use one for a `choice` step.
- Guided questions report completion, not a score. Admins also see how many answers had to be shown.
- An `ask` may use earlier answers; students receive it only when they reach that step. Never put
  an answer in `instruction`, a `label` or `visual.description`.

**Do not write long division by hand.** Generate it, then check it:

```powershell
.\venv\Scripts\python.exe .github\skills\mx-create-gp\gp_tool.py long-division gp_drafts\division.json 36/2 65/5 72/3 --title "Long division"
```

It supports a two-digit number divided by 2 to 9 with a two-digit answer and something left after the
first round, with or without a remainder. When there are no more digits to bring down, the last
number is labelled "left over" and the student writes the quotient, plus the remainder if there is one. Generators live in [`gp/generators.py`](../gp/generators.py) and
return ordinary questions that can be edited afterwards.

## Input types

A logical answer is one input, graded once per try, even when it shows several boxes.

| `type` | `answers` format | Optional settings | Valid student input (invalid input consumes no try) |
|---|---|---|---|
| `integer` | JSON integers: `[36]` | — | Optional sign and digits: `07`, `-3`. Not `7.0`. |
| `decimal` | JSON numbers or decimal strings: `["0.6"]`, `[12]` | `tolerance` (absolute) | `0.5`, `.5`, `-1.25`. No commas, spaces or fractions. |
| `percent` | Same as `decimal`, in displayed units (`60` means 60%) | `tolerance` | As `decimal`; the `%` is shown by the renderer. |
| `fraction` | `"n/d"` strings: `["5/4"]` | `mode`: `equivalent` (default) or `simplest`; `proper`: `true` to require a proper fraction | Two integer boxes; denominator not 0. Negative only through the numerator. |
| `mixed` | `"w n/d"` strings: `["1 1/4"]` | — | Whole ≥ 1 and a proper fractional part. Compared by value. |
| `choice` | Option IDs: `["B"]` | `options` (2–6, required) | One option selected by click, tap, or Enter/Space. |

Grading uses exact decimal or rational arithmetic, never binary floating point.

- **Equivalent fractions:** `2/4` matches `1/2`.
- **Simplest mode:** `2/4` is a valid try but incorrect when the answer is `1/2`. List answers
  in simplest form.
- **Several answers:** any listed value is correct; use this for genuinely different answers,
  not for equivalent forms that the type already accepts.
- **`choice`:** every option has a short `label` (text or LaTeX). Either **all** options have a
  `region` (clickable areas over the SVG) or **none** do (a button group). Use 3 or more options
  so the single retry is not a forced guess; 2 options is acceptable only for true/false.
  A wrong first choice stays marked and disabled during the retry.

## Placement

Each input is placed exactly once, in one of these ways:

| Placement | How | Allowed types |
|---|---|---|
| Inline | A `{{input_id}}` placeholder in a `content` line | All types (a `choice` renders as buttons) |
| Fraction part | `{{4/input_id}}` (given numerator 4, input as denominator) or `{{input_id/15}}` in a `content` line | `integer` only |
| Overlay | `overlay: {x, y, width, height}` over the question's SVG | All except `choice` |
| Regions | `region` on every option | `choice` only |

**Put the input exactly where the number is missing.** Never draw a blank (`□`, `\square`,
`\Box`, `___`) and then ask for the missing number in a separate box: the validator warns about
drawn blanks. Write `2 × {{x}} = 12`, `$\dfrac{2}{3} =$ {{4/den}}`, or overlay the box on the
blank in the diagram.

Coordinates are SVG viewBox units with `x`, `y` at the top-left. Overlays and regions scale
with the diagram. Suggested overlay sizes: at least 26 × 32 units for one digit, about 56 × 34
for two or three digits, about 50 × 64 for a stacked fraction and about 90 × 64 for a mixed
number. Overlays sit in empty space; choice regions should cover the thing being clicked
(a point and its letter, a table row, a bar) without overlapping each other.

To require a specific form such as "write it in twelfths", print the denominator and ask for
the numerator with an `integer` input; a `fraction` input accepts any equivalent fraction in
`equivalent` mode.

## Hints, default hints and solutions

Every input needs a `default_hint` and a worked `solution`. `hints` is an ordered list of
targeted feedback; the first matching hint is shown after an incorrect first try, otherwise the
`default_hint`. After a second incorrect try, the correct answer and `solution` are revealed.
Guided questions add a `second_hint` and reveal after the third try.

Each hint has exactly one condition, evaluated against the normalized value of that input only:

| Condition | Matches when the submitted value… | Types |
|---|---|---|
| `equals: v` | equals `v` by value (`2/4` equals `1/2`) | all |
| `equals_exact: "2/4"` | is written exactly like this (after trimming) | numeric types |
| `any_of: [v, …]` | equals any listed value | all |
| `between: {min, max}` | lies in the inclusive range | numeric types |
| `not_simplest: true` | equals an answer but is not in simplest form | `fraction` |
| `sign_error: true` | equals the negation of an answer | `integer`, `decimal`, `percent`, `fraction` |

For `choice`, values are option IDs and only `equals` and `any_of` apply. For fractions and
mixed numbers, `between` bounds use the same string form, for example
`{"between": {"min": "0/1", "max": "1/2"}}`. Hints are tried in order and the first match
wins, so list narrow conditions before broad ones. A hint whose condition can match a correct
answer, or whose listed values are all caught by an earlier hint, can never be shown and
produces a warning.

## Text, LaTeX and placeholders

- LaTeX uses KaTeX delimiters `$…$` and `$$…$$`; any command KaTeX supports may be used.
  Allowed in `instruction`, `content`, input
  `label`, option `label`, hint `message`, `default_hint` and `solution`. In JSON, escape
  backslashes: `"$\\frac{5}{4}$"`.
- Line breaks: each `content` entry is shown on its own line, and a `\n` inside `instruction`,
  a `content` line, a hint, `default_hint` or `solution` starts a new line. Write multi-line
  text with `\n` (or separate `content` entries) rather than one long paragraph.
- `{{input_id}}` placeholders appear only in `content` lines, outside math delimiters.
- SVG text is plain text and never contains LaTeX.

## SVG rules

- `visual.svg` is one self-contained `<svg>` with a `viewBox`. `visual.description` describes
  the diagram for screen readers. Overlays and regions require a `visual`.
- Keep diagrams small: a viewBox wider than 400 units produces a warning.
- Allowed elements: `svg`, `g`, `defs`, `use`, `symbol`, `marker`, `pattern`, `clipPath`,
  `linearGradient`, `radialGradient`, `stop`, `line`, `polyline`, `polygon`, `rect`, `circle`,
  `ellipse`, `path`, `text`, `tspan`, `title`, `desc`.
- Allowed attributes are presentation and geometry attributes (`x`, `y`, `width`, `height`,
  `cx`, `cy`, `r`, `rx`, `ry`, `x1`–`y2`, `points`, `d`, `transform`, `viewBox`, `fill`,
  `stroke`, `stroke-width`, `stroke-dasharray`, `opacity`, `font-family`, `font-size`,
  `font-weight`, `text-anchor`, `dominant-baseline`, `marker-start`, `marker-end`, `id`,
  `href`, `refX`, `refY`, `markerWidth`, `markerHeight`, `orient`, `offset`, `stop-color`, …).
  The complete list is `ALLOWED_ATTRIBUTES` in [`gp/svg.py`](../gp/svg.py).
- References must be local: `href="#id"` and `url(#id)` only. IDs are scoped per diagram.
- Rejected: `script`, `foreignObject`, `image`, `style` elements and `style` attributes (use
  presentation attributes such as `fill` and `font-size` instead), any `on*` attribute,
  any attribute not listed above, and external, `data:` or `javascript:` URLs. Raster images
  and Base64 assets are not allowed.
- Use SVG for graphs, tables, number lines, area and bar models, grids, shapes and simple
  illustrations. Put answer boxes over table cells or graph points with overlays or regions.

## Rules the schema cannot express

The server rejects a document that breaks any of these, reporting the question ID and JSON path:

1. Question IDs are unique in the document; input IDs are unique within their question;
   option IDs are unique within their input.
2. Every input is placed exactly once (see [Placement](#placement)); every placeholder names an
   input in the same question; placeholders sit outside `$…$`.
3. Overlays and regions lie inside the SVG viewBox and the question has a `visual`.
4. The SVG parses and passes the [SVG rules](#svg-rules).
5. `choice` answers are option IDs of that input; hint option IDs exist.
6. `fraction` answers with `proper: true` are proper; `simplest`-mode answers are in simplest
   form; `mixed` answers have a proper fractional part.
7. `between.min` ≤ `between.max`.
8. With `steps`, every input is in exactly one step and has a `second_hint`; `prompt` is a
   `checklist` line; `show` ids exist in the SVG; `arrow_from` lies inside the viewBox. Without
   `steps`, `second_hint` is not allowed.

Warnings (accepted, shown to the admin): viewBox wider than 400 units, overlapping regions,
a `choice` with 2 non-true/false options, and unreachable hints.

## Upload API

`POST /api/gp-uploads` creates a **draft** GP that appears on `/gp/list` for review, editing and
publishing. Uploading never publishes and never assigns.

- **Authentication:** `Authorization: Bearer <token>`, using a token from
  **Admin → Question upload tokens** (`/admin/question-upload-tokens`). The token's user must
  be active with the `admin_new` role.
- **Request body** (`Content-Type: application/json`, at most 1 MB):

  ```json
  {"submission_id": "<uuid>", "document": { "schema_version": "1.0", "title": "…", "questions": [] }}
  ```

- **`201 Created`:**

  ```json
  {"submission_id": "<uuid>", "gp_code": "GP-0007", "status": "draft",
   "edit_url": "/gp/GP-0007/edit", "warnings": []}
  ```

- **Retries:** repeating a `submission_id` with the same document returns `200` with the
  original body and creates nothing. The same `submission_id` with a different document
  returns `409`.
- **`422 Unprocessable Entity`:** nothing is saved.

  ```json
  {"errors": [{"question": "Q02", "path": "questions[1].inputs[0].answers[0]",
               "message": "Answer must be an integer."}],
   "warnings": []}
  ```

  `question` is `null` for document-level errors. `path` uses dotted keys and zero-based
  indexes and matches the editor's error display (`Q02 › inputs[0].answers[0]`).
- **Other errors:** `400` malformed JSON or missing fields, `401` missing or revoked token,
  `403` the token's user is not `admin_new`, `413` body too large.
