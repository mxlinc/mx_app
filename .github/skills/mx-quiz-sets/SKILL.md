---
name: mx-quiz-sets
description: Turn all unused question-bank questions into draft quizzes with one shared title. Preview the split and ask for the title before creating anything.
---

# MX Quiz Sets

Use this skill when the user invokes `/mx-quiz-sets` or asks to divide unused
question-bank questions into equally titled quizzes. Work in MX App, not the
question-generation workspace. Do not create a quiz until the user approves
the preview and supplies a nonempty shared title.

## Rules

- "Unused" means the question ID does not occur in **any** quiz's comma-separated
  `question_ids`, including archived and draft quizzes. Match whole IDs, not
  substrings.
- Include all unused questions, ordered by ascending question ID. Do not
  filter by topic, level, type, or upload job, and do not reuse a question.
- Start with as many five-question quizzes as possible. Distribute the
  remaining zero to four questions across the **last two** quizzes, evenly;
  put an odd extra question in the last quiz. Examples:
  - 30: `5, 5, 5, 5, 5, 5`
  - 31: `5, 5, 5, 5, 5, 6`
  - 32: `5, 5, 5, 5, 6, 6`
  - 33: `5, 5, 5, 5, 6, 7`
  - 29: `5, 5, 5, 7, 7`
- With zero unused questions, report that there is nothing to create.
- With five unused questions, create one five-question quiz after approval.
  For other counts below ten, ask the user to approve an explicit split.
  Never silently leave questions unused or create oversized sets.
- All titles must exactly match the user's title. Description, topic, subtopic,
  and level are empty strings. Status is `draft`; standard quiz codes and
  prepared question JSON are required.
- Do not modify question content or metadata, assign quizzes to students or
  units, publish quizzes, change hosting configuration, or commit code.

## Procedure

Run commands from the repository root using `.\venv\Scripts\python.exe`.
The tool uses the configured `DATABASE_URL` and `APP_SCHEMA`, just like the
application. Never print credentials, environment-file contents, or student
records.

### 1. Read-only preview

```powershell
.\venv\Scripts\python.exe .github\skills\mx-quiz-sets\quiz_sets.py preview
```

The output is JSON with the database host/schema, all unused question IDs,
and proposed groups. Verify that the target is the intended live database;
ask the user if it is ambiguous. Connection errors are blockers, not permission
to use the local SQLite database or another schema.

Show the unused count and sizes (for example, **30 questions -> 6 quizzes of
5**). Use `ask_user` to ask for the shared title and confirmation of this
split. If `groups` is null, ask for explicit group sizes that cover every ID.
If the user cancels or declines, do not write anything.

Keep the approved question IDs and group sizes in session context. Do not
rediscover a different set and create it without fresh approval.

### 2. Create the approved sets

Pass the exact IDs from the preview, the approved sizes, and title:

```powershell
.\venv\Scripts\python.exe .github\skills\mx-quiz-sets\quiz_sets.py create --title "Benchmark Percent" --ids "2956,2957,2958,2959,2960" --sizes "5"
```

This example is illustrative; use the actual approved IDs. Quote titles
safely as a PowerShell literal, escaping apostrophes by doubling them; never
interpolate user input as executable shell code.

The tool rechecks the complete unused inventory and creates all quizzes in one
transaction using the application's existing HTML builder and quiz-code helper.
If the inventory changed, rerun preview and ask for approval again. An uncertain
commit or verification failure requires inspecting the database first; never
blindly retry or create duplicate quizzes.

### 3. Report verified results

Only report success when the tool returns verified results. Report the actual
quiz count, shared title, sizes, draft status, blank fields, quiz codes, and
remaining unused count. Do not claim none remain if the verification says
otherwise (new questions may have arrived during creation).

Example:

> Created and verified six **draft** quizzes, each titled **Benchmark Percent**
> with five questions. Description, topic, subtopic, and level are blank.
>
> Quiz codes: `Q-0557` through `Q-0562`. All 30 previously unused questions are
> assigned; none remain unused.

For a mixed split, say, for example, "three with five questions and two with
seven." Include the actual codes rather than assuming they are consecutive.
