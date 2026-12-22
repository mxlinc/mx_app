# MHS question design and upload specification

MHS uses the existing question bank and quiz execution tables; no new database
table or migration is required. OHS questions, storage, rendering and grading
remain unchanged.

## 1. Behavior

- MHS means **Multi Hotspot**: one image and 1-5 rectangular hotspots total,
  including correct and incorrect regions.
- Each hotspot has a unique ID and is either correct or incorrect. At least
  one must be correct. Correct regions are not visually marked before submission.
- Each question chooses one mode:
  - `single`: select one location; it is correct if it lies in any correct
    hotspot.
  - `all`: select locations in **every** correct hotspot and nowhere else.
    Order does not matter. One selection per correct hotspot is required;
    extra selections, including a second selection in the same hotspot,
    make the answer incorrect.
- Scoring is all-or-nothing. Selecting an incorrect hotspot or empty image
  space is incorrect. At least one selection is required.
- Hotspot outlines are `visible` or `hidden`, configured per question. Visible
  outlines show *all* hotspots identically, not just correct ones. Hidden mode
  shows none. Selections are unnumbered circular dark metallic-blue markers
  with a glowing rim; they stay circular on any image aspect ratio.
- In `single` mode a new selection replaces the previous one. In `all` mode
  students can place up to five markers. Click anywhere on the image to select,
  or click an existing marker again to remove it before submission, including
  when five markers are already selected. There are no separate region,
  removal or clear-all buttons. A click outside every hotspot still places a
  marker and counts as an incorrect selection.
- On Submit, immediately lock the selected answer so it cannot be changed.
  Show correct/incorrect feedback and save the answer. On an incorrect
  answer, highlight all correct hotspots and display the author's optional
  incorrect-answer feedback. Do not display that feedback for a correct answer.
  The question stays locked; the student clicks Next to continue. There is no
  second answer attempt.

## 2. Authoring and compatibility

- Provide a separate MHS type in question creation, editing, preview, bulk
  editing, question lists, quizzes and student/admin review. The author can
  draw, resize, move and delete up to five rectangles; set correct regions,
  selection mode and visibility; and preview the real student interaction.
- Require one valid PNG or JPEG image and meaningful nonempty alt text.
  Text/LaTeX question stems and optional feedback follow existing question
  conventions. The author can add, edit and remove feedback.
- Persist coordinates as fractions of the **original image**: `x`, `y`,
  `width`, `height`, each between 0 and 1, with at most six decimal places.
  Width and height must be positive; `x + width <= 1` and
  `y + height <= 1`. Validate using exact decimal arithmetic so rounding does
  not accidentally allow an out-of-bounds rectangle.
- Rectangles must not overlap **or share an edge or corner**, so boundary
  selection is unambiguous. A point on a rectangle boundary counts as inside.
  Reject zero-size rectangles, duplicate IDs, missing/unknown correct IDs,
  nonfinite coordinates and unsupported modes or visibility values.
- Apply the same MHS validation to browser authoring, edits and both upload
  paths. Validate the fully assembled question **before committing**. A failed
  save must not alter an existing question, quiz or referenced image.
- Image files and database transactions are separate: stage new images,
  promote them safely, clean up after known failures, and reconcile orphan
  files after uncertain commits. Never delete an image still referenced by a
  question or baked quiz.
- New MHS uses only fractional coordinates. Do not migrate, reinterpret,
  revalidate or rewrite existing OHS pixel or fractional hotspots.

### Stored question shape

This is the conceptual `q_bank.json` shape; server-generated HTML and standard
metadata may be added consistently with other question types. The server
assigns the question ID and image URL.

```json
{
  "id": 123,
  "type": "mhs",
  "stem": {
    "latex": "Select all the triangles.",
    "feedback": {"latex": "A triangle has three sides."}
  },
  "image": {"src": "/qimage/123-example.png", "alt": "Three shapes"},
  "mode": "all",
  "visibility": "visible",
  "hotspots": [
    {"id": "hotspot1", "x": 0.1, "y": 0.1, "width": 0.2, "height": 0.3},
    {"id": "hotspot2", "x": 0.4, "y": 0.1, "width": 0.2, "height": 0.3},
    {"id": "hotspot3", "x": 0.7, "y": 0.1, "width": 0.2, "height": 0.3}
  ],
  "answer": {"correct_hotspot_ids": ["hotspot1", "hotspot3"]}
}
```

Like existing quiz questions, MHS is graded in the browser. The answer,
hotspot geometry and feedback are present in page data and can be inspected;
`hidden` only controls visual display.

## 3. Student interaction and reliability

- Convert pointer/touch coordinates relative to the *displayed image*, not
  the viewport, to fractions of the image. Keep the image, outlines and
  markers aligned after load, resize, orientation changes and scrolling.
  Disable selection until the image is loaded; show a useful error if it fails.
- Support mouse, touch and keyboard. Use arrow keys to move the image cursor
  and Enter or Space to toggle a selection in either visibility mode. Show
  the cursor only during keyboard navigation, not after pointer clicks.
  Markers are keyboard-focusable for removal with Enter or Space. Provide
  instructions, focus indication and non-color-only feedback.
- The browser grades the selected fractional image points using the question
  loaded on the page, then records the result in `quiz_execution` through the
  same endpoint used by other question types.
- On a save error, **Retry save** resends the same locked answer while the page
  remains open. This is not a second answer attempt. The pending answer is not
  retained across a reload; a lost connection or reload can still lose work.
- An open page keeps its loaded question after an admin edit and sync. Reloading
  loads the current synced quiz. Quiz syncing excludes `ZZ`-prefixed quizzes.
  Admin review uses the current question content, not a historical version.

## 4. Upload format

Both mixed browser ZIP upload and the sequential upload-job API support MHS.
They retain the existing file limits, authentication, job pacing, idempotency
and result format in [the current upload specification](QUESTION_UPLOAD_SERVICE.md).
An MHS question requires an image, so it must be in a ZIP. Existing text,
ZIP, MCQ, MR and FILL uploads remain unchanged.

The ZIP contains root `questions.txt` and image files under `images/`. Every
MHS block uses single-line fields:

```text
question=Select all the triangles.
type=MHS
feedback=A triangle has three sides.
image=images/shapes.png
image_alt=Three shapes arranged left to right
mode=all
visibility=visible
hotspot1=0.1,0.1,0.2,0.3
hotspot2=0.4,0.1,0.2,0.3
hotspot3=0.7,0.1,0.2,0.3
answer=hotspot1,hotspot3

question=Select any triangle.
type=MHS
image=images/shapes.png
image_alt=Three shapes arranged left to right
mode=single
visibility=hidden
hotspot1=0.1,0.1,0.2,0.3
hotspot2=0.7,0.1,0.2,0.3
answer=hotspot1,hotspot2
```

### MHS field rules

| Field | Rule |
|---|---|
| `question` | Required nonempty stem; existing single-line and LaTeX rules apply. |
| `type` | Required `MHS`, case-insensitive. |
| `feedback` | Optional single-line text/LaTeX shown only after an incorrect answer; stored as `stem.feedback`. |
| `image` | Required ZIP image path using the existing image path and file rules. |
| `image_alt` | Required nonempty single-line image description. |
| `mode` | Required `single` or `all`. |
| `visibility` | Required `visible` or `hidden`. |
| `hotspot1` ... `hotspot5` | One to five, numbered consecutively from 1. Each value is `x,y,width,height` using the fractional geometry rules above. |
| `answer` | Required comma-separated distinct hotspot IDs from this block. In `single` any one is correct; in `all` every listed ID is required. |

Field order after `type=MHS` is not significant. Field names and IDs are
case-insensitive; values for mode and visibility are case-insensitive. Reject
duplicate MHS fields and unknown MHS field names with a per-question error;
do not silently ignore a misspelled field. Existing types retain their current
parsing behavior. Duplicate or invalid `image=` references remain subject to
existing archive-level validation.

Reject MHS in a plain text upload; never create a question without its image.
Within an otherwise valid ZIP, a malformed MHS block must return a specific
per-question failure and must not persist a question or leave a referenced
partial image. Other blocks continue under existing mixed-upload rules.
Successful API results use the existing result structure with `"qtype":"MHS"`.
Do not overwrite MHS geometry or alt text when attaching the image; the current
generic image attachment replaces the image object and must be adapted safely
without changing other types.

## 5. Acceptance checks

- Create, edit, preview, upload, publish, execute, resume and review both modes
  with visible and hidden hotspots. Test one and five rectangles, correct and
  incorrect regions, outside clicks, duplicates, edges and selection removal.
- Verify optional text/LaTeX feedback survives authoring, editing and both
  upload paths, appears after an incorrect answer, and does not appear for a
  correct answer or before submission.
- Reject invalid geometry, overlaps, bad IDs, missing images, malformed
  coordinates and duplicate fields without leaving persisted partial changes.
- Exercise image-load failure, mouse/touch/keyboard, browser resize, narrow
  screens and accessible feedback. Hidden regions must not be visually drawn
  before submission.
- Simulate save failure, retry, duplicate submission, completion failure and
  an admin edit during an open attempt. Confirm the answer remains locked and
  no second answer attempt is offered.
- Verify browser and API ZIP uploads, per-question error reporting, existing
  archive limits and mixed uploads. Regression-test existing OHS questions,
  old pixel/fraction geometry, existing question types and image replacement.
- Measure student latency while uploading and during concurrent MHS use; the
  design alone does not guarantee performance or isolate upload work.
