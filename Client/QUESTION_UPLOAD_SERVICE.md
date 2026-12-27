# Sequential question uploads

The question-generation client can submit mixed MCQ/MR/FILL questions as a text
file or a ZIP with images, without a browser. MHS is supported for ZIP
uploads; see [the MHS specification](MHS_QUESTION_SPEC.md). Submission creates a durable job,
then the client stays running and requests one question at a time. Admins can
inspect the job and individual results on the **Question Upload Jobs** dashboard
page. OHS is not supported. The onscreen bulk upload also accepts the same ZIP
format, processing it immediately and applying the metadata entered on screen.
Its existing MCQ-only, Fill-only, and mixed text formats remain available.

## Worked-solution feedback

MCQ, MR, FILL and MHS support one optional question-level `feedback=` field
in mixed uploads. The value is a brief worked solution in text and LaTeX, on
one physical line; mathematical expressions use the existing `$...$` or
`$$...$$` delimiters. Authors should provide a solution for every newly
generated question, but the field remains optional so existing questions and
uploads continue to work. MHS rules and examples are in
[its specification](MHS_QUESTION_SPEC.md).

```text
question=Solve $2x+3=7$.
type=MCQ
feedback=Subtract $3$: $2x=4$. Divide by $2$: $x=2$.
opt1=$2$
opt2=$5$

question=Calculate.
type=FILL
feedback=Adding $2$ and $3$ gives $5$.
label1=$2+3=$
answer=5
```

- On an incorrect submission, show the question's worked solution after
  grading; do not show it before submission or after a correct submission.
  For FILL, show it once if any blank is incorrect. Keep existing answer
  indicators, scoring, locking and navigation unchanged.
- Both mixed browser uploads and the sequential upload API accept the field
  for text and ZIP files where the question type is supported. It uses the
  existing editor and `stem.feedback` LaTeX/HTML representation; no new
  table is needed. Edits use the existing quiz sync process.
- A supplied empty or duplicate feedback field produces a per-question
  validation error. Like answers, feedback in browser question data is
  inspectable before submission; visual hiding is not secrecy.
- Feedback uses the existing question HTML renderer and must come from trusted
  authors. Do not include raw HTML in feedback.

The separate legacy MCQ-only and Fill-only browser upload formats do not
accept this field; use Mixed mode. OHS behavior is unchanged.

## Deployment

1. The `prod.question_upload_token` and `prod.question_upload_job` tables were
   created and verified in `prod` on 2026-11-30, as reported by the administrator.
   For another database, run [the PostgreSQL migration](../migrations/question_upload_jobs.sql)
   before deployment; replace `prod` and the `ix_prod_` index prefixes if it
   uses another schema. For both existing and new databases, also run
   [the ZIP migration](../migrations/question_upload_job_archive.sql), adjusting
   the schema as needed. MHS requires no additional migration.
2. Deploy the application and its dependencies. Ensure `SECRET_KEY` is a strong,
   private value, HTTPS is enabled, and `QIMAGE_PATH` is writable, durable and
   shared by the web instances that process and serve images. The existing
   browser login's password handling is separate from this feature and should
   be improved before relying on it as a security boundary.
3. Sign in as an active `admin` or `admin_new` and open **Upload API Tokens**.
   Create a labeled token, copy it immediately into the client's Windows
   Credential Manager, and revoke it from the same page if lost. The token is
   shown only once and can only submit question uploads.
4. Test a 50-question upload while five student users are active. If there is
   noticeable impact, run uploads off hours. There is no separate worker to
   provision; processing uses the web service and its database.

The server allows only one upload question to process at a time and requires
at least 10 seconds between question results, across jobs. This leaves gaps for
students but does not guarantee request priority or limit the duration of a
single question. Measure student latency on the deployed infrastructure.

## API

`GET /api/question-upload-capabilities` requires the same bearer token and
returns `{"version":1,"owner_id":123,"zip":true,"feedback_types":["MCQ","MR","FILL","MHS"],"fill_response_types":["fraction","simplest_fraction"]}`.
`owner_id` is the authenticated administrator's ID and lets a client detect a
change of job owner before retrying an uncertain submission.
Clients that require worked solutions should check this before submitting;
a missing endpoint or missing required type means the deployed service must
be updated before upload.

`POST /api/question-upload-jobs` accepts a bearer token in `Authorization`,
a UUID in `Idempotency-Key`, and exactly one multipart `file` field. The file
must be either a UTF-8 `.txt` (up to 1 MiB) or a `.zip` (up to 10 MiB),
containing 1-50 `question=` blocks. No topic, subtopic, level, or type form
fields are accepted; mixed upload is used and the metadata fields are empty.

### Question file format

Each question starts with `question=` and has a `type=MCQ`, `type=MR`,
`type=FILL`, or `type=MHS` line before its type-specific fields. MHS requires a
ZIP and follows [its field rules and examples](MHS_QUESTION_SPEC.md#4-upload-format).
Each field must be on one
physical line; blank lines between questions are optional. The first `=` on a
line separates the field name from its value. Unknown field names are ignored
for MCQ/MR/FILL; MHS rejects unknown and duplicate fields.
Values can contain LaTeX; see [LaTeX authoring guidelines](LATEX_AUTHORING_GUIDELINES.md).
Those general guidelines include multiline examples, which must be adapted to
single-line fields for this upload format.

```text
question=What is $2 + 2$?
type=MCQ
opt1=$4$
opt2=$3$

question=Select both even numbers.
type=MR
opt1=$2$
opt2=$4$
opt3=$5$
answer=opt1,opt2

question=Calculate.
type=FILL
label1=$2 + 3 =$
answer=5
label2=Color
answer=blue
```

MCQ and MR require at least two options. MCQ always uses `opt1` as the correct
answer; MR requires at least two correct option IDs in `answer=`. FILL requires
one or more `label#=` / `answer=` pairs. A finite numeric answer is stored as a
number; a nonempty nonnumeric answer is stored as text. Non-finite numeric
values such as `nan` and `inf` are rejected. Dollar signs surrounding an entire
FILL answer are stripped before parsing. Each question can independently succeed
or fail validation.

For a fraction response, place `response_type=fraction` (or
`response_type=simplest_fraction`) after its `label#=` and before the next
label, and provide `answer=a/b` with an integer numerator and positive integer
denominator. `fraction` accepts equivalent fractions; `simplest_fraction`
requires simplest form and stores the supplied answer in lowest terms, even
when the supplied answer is not reduced. Without `response_type`, existing
numeric/text inference is unchanged, so a plain `a/b` answer remains text. Clients must
check `fill_response_types` before submitting such a file: older servers ignore
the field and would silently save the fraction as text. This applies to
browser uploads too; deploy the updated service before using the field.

### ZIP client format

The service and onscreen upload use the same ZIP format and image validation.
Onscreen, selecting a ZIP automatically selects Mixed mode. The archive must
contain `questions.txt` at its root. Refer to an optional image for a question
with one `image=` line anywhere inside its block:

```text
questions.zip
  questions.txt
  images/
    triangle.png
    diagram.jpg
```

```text
question=What shape is shown?
type=MCQ
image=images/triangle.png
opt1=Triangle
opt2=Square

question=Calculate the value.
type=FILL
image=images/diagram.jpg
label1=x =
answer=5
```

* `questions.txt` must be UTF-8 and at most 1 MiB. Question syntax and answer
  rules are the same as the existing mixed text upload (`opt1` is the MCQ
  correct answer; MR uses `answer=opt1,opt2`; FILL uses `label#=`/`answer=`).
* Images are optional for MCQ/MR/FILL; MHS requires an image.
  Multiple questions may reference the same image. At most one image can be
  attached to each question. MHS requires `image_alt`; other types save empty alt text.
* Image paths are case-sensitive and must match archive entries exactly. Use
  `images/<filename>` with no nested directories. Filenames must start with an
  ASCII letter, digit, `_`, or `-`; the remaining name may also contain `.`.
  The part before the extension is limited to 128 characters. Use `.png`,
  `.jpg`, or `.jpeg` extensions; the actual content must match.
* PNG and JPEG images may each be at most 5 MiB and 10 million pixels.
  The ZIP may contain at most 50 image files, plus `questions.txt` and an
  optional `images/` directory entry. Total uncompressed size is at most
  20 MiB. Duplicate paths, other files/directories, encrypted entries and
  compression methods other than stored or deflate are rejected. Only the
  first frame of an animated PNG is saved.
* The server validates all image files and references at submission. Invalid
  ZIPs, missing or invalid images, and ZIP content exceeding these limits
  return HTTP 400. A file exceeding its upload limit returns HTTP 413. In the
  service API, the respective `error.code` values are `invalid_file` and
  `file_too_large`. A plain `.txt` with an `image=` line is rejected; use a ZIP
  instead. ZIPs can contain at most 50 questions in either upload path.

An accepted ZIP is stored in the database with the job so it survives restarts
and can be resumed on another web instance. For each successful question, the
referenced image is converted to PNG and saved to `QIMAGE_PATH`; the question
JSON points to its `/qimage/...` URL. The stored ZIP is removed from the job
after its final result is committed. A crash or uncertain database commit may
leave an unreferenced image file; do not remove files referenced by questions.

### Submission and recovery

After the file and job are committed, the response is HTTP 202:

```json
{"submission_id":"<uuid>","job_id":"<uuid>","status":"submitted"}
```

Replaying the same ID and exact uploaded bytes for the same admin returns HTTP
200 and the original job ID. A different file with the same ID returns 409.
The acceptance response always says `submitted`, even on replay; use the status
endpoint to find the job's current state.
For ZIPs this includes archive bytes, not just extracted contents: clients must
persist and reuse both the ID and the original file if the response is lost.
Jobs are limited to 20
queued/running and 10 new submissions per admin per minute.

`GET /api/question-upload-jobs/<job_id>` returns `job_id`, `status`,
`processed`, `total`, and `results` for the job owner. For example:

```json
{
  "job_id": "<uuid>",
  "status": "running",
  "processed": 1,
  "total": 2,
  "results": [
    {"n": 1, "ok": true, "id": 123, "preview": "What is $2 + 2$?", "qtype": "MCQ"}
  ]
}
```

`results` is ordered by question number; `processed` includes both successful
and rejected questions. A rejected result has `n`, `ok: false`, and `error`,
and may also have `preview`. Status is `queued`, `running`, `completed`,
`partially_failed`, or `failed`.

To process the next question, send
`POST /api/question-upload-jobs/<job_id>/questions/<number>`, starting at 1.
The response contains the same progress fields plus the requested `result`.
Replaying the same question number returns its recorded result without saving
it again. Requests out of order return 409. A 429 response includes
`Retry-After`; clients must wait at least that long. The client should also
wait 10 seconds after each successful question before requesting the next.
Continue through rejected questions and report the terminal status
(`completed`, `partially_failed`, or `failed`).

Each successful processing response includes a `result` object for the
requested number in addition to the progress fields above. A validation
failure is still HTTP 200, with `result.ok` set to `false`; continue with the
next question. To resume, retrieve the job status and request
`processed + 1` if it is not terminal. If a processing response is lost, retry
the same question number; the recorded result is returned without creating a
duplicate.

Errors use `{"error":{"code":"...","message":"..."}}`. Invalid requests and
files return 400, invalid tokens 401, inaccessible jobs 404, conflicts or
out-of-order processing 409, oversized uploads 413, and rate limits 429.
For 429, wait at least the `Retry-After` seconds before retrying. For a
processing 500 (`processing_error`), retry the same question number; the
service may already have committed it. Do not retry a rejected question with a
new number or silently treat it as saved.

The service calls the same mixed-question processor as the interactive upload.
Each successful question and its result are committed together. If the client
stops, the job waits until the client resumes; no background process continues
it. The admin view shows the latest 100 jobs and links to saved questions.
