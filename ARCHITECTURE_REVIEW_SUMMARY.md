# MX app: architecture review

## Current design

`admin_new` creates questions, quizzes, guided practices, videos and interactions, then assigns units to `student_new`. Students open assigned work and submit answers; admins review progress. The new workflows reuse shared user and work tables. Standard quizzes support MCQ, multiple response, fill, hotspot, FEVAL and algebra; guided practice has its own player and grading.

The app is one Flask service backed by a configured database. Quiz content is pre-rendered; guided practice pins attempts to published versions. This review excludes deprecated pages but includes shared tables and services.

## Decisions

1. **Protect student response time during uploads.** The browser uploader processes a whole file in one request; the upload-job API processes questions in request handlers, not a separate worker. Math rendering can launch Node processes. These compete for service capacity; the actual cause of the reported slowdown is **not yet measured**. **Action:** measure student latency during both upload paths, worker saturation, CPU and database waits; then isolate uploads in a bounded background worker and tune web/database capacity based on results. ([browser upload](qb/questions.py#L1435), [job processing](qb/upload_jobs.py#L251), [rendering](qb/handlers/common.py#L20))

2. **Prevent lost work and incorrect completion.** A failed quiz answer save is logged only in the browser; the student can still advance. Completion can also appear successful after a failed request, and the server scores whatever answers were saved. **Action:** show save failures, retain answers for retry, make retries safe, and require every expected answer before completing. ([player](static/js/quiz-controller.js#L137), [completion](qb/execution.py#L199))

3. **Protect student records and scores.** Quiz endpoints accept student IDs and correctness from the browser; login compares passwords directly. **Action:** bind quiz activity to the signed-in student and assigned work, grade on the server, and migrate passwords to secure hashes. Preserve deliberate admin review access. ([quiz API](qb/execution.py#L272), [login](lms/routes.py#L21))

4. **Harden algebra before broad use.** Equivalent equations such as `x=2` and `2x=4` are rejected; a validation timeout or network failure is shown as a wrong answer. Parsing and earlier symbolic operations are not covered by the three-second timeout. Blank accepted answers can pass authoring validation. **Action:** define supported equivalence, validate authored expressions, limit and isolate computation, and offer retry on grading failure. ([grading](qb/execution.py#L96), [feedback](static/js/template-handlers.js#L606), [validation](qb/handlers/algebra.py#L73))

5. **Harden hotspots before broad use.** Fractional rectangles extending outside the image pass server schema validation. Existing geometry tests do not establish end-to-end behavior across image sizes and devices. **Action:** validate complete bounds and test drawing, resizing, touch/click and grading in the real player. ([schema](schemas.py#L416), [geometry tests](tests/test_ohs_hotspot.js))

6. **Prepare for more content and students.** The student home loads all work rows and performs extra queries per guided practice; bulk unit assignment checks items individually. Quiz-to-question membership is stored as text and quiz rebuilds scan it; standard quiz attempts are not pinned to a version. **Action:** measure and batch hot queries, add indexes informed by query plans, and plan normalized membership and versioned quiz attempts before content growth makes changes disruptive. ([student home](lms/routes.py#L1037), [assignment](lms/routes.py#L1880), [rebuild](qb/quizzes.py#L61), [GP versions](gp/attempts.py#L96))

7. **Establish a release gate.** Add end-to-end tests for all six quiz types, save failures, simultaneous activity and upload/quiz overlap, plus repeatable load tests with agreed response-time targets. Bulk text/ZIP upload currently supports only MCQ, multiple response and fill—not hotspot or algebra. ([upload parser](qb/questions.py#L1494))

## Confidence and scope

Code review and isolated tests only: 28 upload-job, 7 guided-practice student, 7 hotspot schema and 8 hotspot geometry tests passed. Hotspot bounds and algebra examples were independently checked. No production load test, live database inspection, deployment worker count or capacity limit was verified. Select items above for a detailed developer plan; no application changes have been made.
