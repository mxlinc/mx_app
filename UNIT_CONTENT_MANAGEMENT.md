# Unit content ordering

On `/units/list`, open a unit's content modal to drag items into a new order,
remove items, sort or reposition selected items, or move them to another unit.

## Selecting items

- Every video (`V-`), quiz (`Q-`) and interaction (`I-`) has a selection
  checkbox, including items marked "not found". Codes with any other prefix
  are not selectable.
- **Select all** toggles every selectable item; the toolbar shows the count.

## Sorting selected items

- **Sort Selected** appears when at least one item is selected and is enabled
  when at least two selected items of the same type have numeric codes.
- Each type is sorted separately by the numeric suffix of its code, not the
  database ID (`Q-2` before `Q-10`). Selected items of a type exchange only the
  positions that type currently occupies; every unselected item, and every
  selected item with a non-numeric code, stays in place.
- Selections remain checked after sorting.
- Sorting and **Move before / Move after** change the draft only. Click
  **Save Order** to persist; Cancel or close the modal to discard.

For example, selecting `V-30`, `Q-20`, `V-10` and `Q-5` in:

```text
V-30 | Q-20 | I-1 | V-10 | Q-5
```

produces:

```text
V-10 | Q-5 | I-1 | V-30 | Q-20
```

## Moving selected items to another unit

Choose a unit in **Move to unit** (all units, grouped by area) and click
**Move to Unit**. After confirmation the items are removed from this unit and
appended to the end of the target unit, in their current order. Items already
in the target unit are not duplicated but are still removed from this unit.
The move is saved immediately (`POST /units/<au_id>/move-items`), together with
this unit's current, unsaved order. Item counts refresh when the modal closes.
Students who were already assigned a moved item keep their work; use the Fine
Tune repair below to relink it to the new unit.

## Fine Tune repairs after content reorganization

Renaming a unit keeps existing student work under the new unit name. When an
item is moved to a different unit or removed from its former unit, existing
student work stays accessible and retains its saved progress.

On `/unit/assign-finetune`, a warning appears when an assigned item is no
longer contained in its saved unit. Select **Reload Units** to review these
items. For each repairable item, choose exactly one current unit that contains
its item code. Applying the repair relinks the existing assignment without
changing its status, score, views, or answered-question count. Items that no
longer occur in any unit remain unresolved and unchanged.

## Regression tests

Run the dependency-free JavaScript tests:

```powershell
node --test .\tests\test_unit_item_selection.js
```

Run Fine Tune unit-repair and move-items tests:

```powershell
python -m unittest discover -s tests -p test_finetune_unit_repair.py
python -m unittest discover -s tests -p test_unit_move_items.py
```

## Unit video and quiz report

Run the read-only report using the configured `DATABASE_URL` and `APP_SCHEMA`:

```powershell
.\venv\Scripts\python.exe .\unit_video_quiz_report.py --output .\unit_video_quiz_report.csv
```

The CSV has one row per video in unit content order, with unit area, unit
name, video code, video name, and the number of quiz entries after that video
and before the next video or end of the unit. Interactions do not interrupt
the count. Quiz entries before the first video are not included. Counts include
missing quiz references and repeated entries. Missing videos are labelled
`Video unavailable`; units without videos have an empty video and count.
Without `--output`, CSV is written to standard output. The file output is
UTF-8 with a BOM for Excel.

Admins can also open **Unit Video Quiz Report** from the dashboard. The page
reads current unit data, excludes the `zz` area (case-insensitive), and marks
zero quiz counts red and counts above the chosen threshold blue. Enter a
non-negative whole number and click **Apply**; the default is 10. Units with
no videos have no quiz count and are not highlighted. The CSV export retains
all areas.

Run the isolated report tests:

```powershell
.\venv\Scripts\python.exe -m unittest discover -s tests -p test_unit_video_quiz_report.py
```

## Latest Report

The admin dashboard replaces Generate Sheet with **Latest Report** at
`/latest-report`. It is also available in the shared header's Actions menu.
Sheet generation endpoints remain available elsewhere.

The report lists completed `Q-` quiz records from `my_work_list`, newest first,
with the student's stored full name (without a parenthesized username),
quiz item code-title, stored score, and last
updated timestamp. The default window is 7 rolling 24-hour days; Apply or Enter
updates it. Positive whole numbers are accepted up to the supported date limit.
Existing work-list timestamps are UTC without a timezone; display timestamps
are converted to America/New_York, including daylight saving time. This is the
latest state of each assignment, not an attempt history.

On page load and after Apply or Enter, only the summary table is shown.
Its columns are **Row#**, **Student**, **#Quiz**, and **#Wrong Questions**, with
one row per student (for example, 1 | Rebecca | 4 | 3). Rows are sorted
alphabetically by displayed student name, ignoring case. Row numbers start at 1,
so the last row number is the number of students in the selected period.
Wrong-question numbers remain red. The detailed report stays newest-first.
The table scrolls horizontally on smaller screens if needed.
It uses the same selected period and counts completed quiz records per account,
keeping students with identical names separate. Wrong questions are summed as
total minus correct from stored scores such as `8 of 10` or `8 out of 10`.
Missing or invalid scores mark the known wrong-question count with an asterisk
and an explanatory note below, rather than implying a complete total. Names fall back
to usernames only when no student name is available. The separate online row
keeps its existing name-and-username display. No additional migration is needed
for these report changes.

Click **Details** below the summary to fetch the detailed table on demand.
No detail rows or quiz titles are sent with the initial page. The request uses
the applied day count and the summary's window end, so delaying the click does
not shift the period. Applying a period again resets to summary-only.
Quiz titles come from the quiz record matched by item code; deleted or missing
quizzes explicitly show `Q-0001-Title unavailable`. Details requests are
admin-only and uncached. Loading, login expiry, and request failures are shown,
and failed requests can be retried without reloading the page.

The compact online row includes only student roles (`student`, `student_new`,
and `new`), not teachers or admins. Authenticated HTML student pages send a
heartbeat every minute. A browser session expires from the online list after
5 minutes without a heartbeat; signing out removes that session immediately.
Multiple browser sessions are deduplicated by user. Both open idle pages and
background tabs send heartbeats, subject to browser timer throttling or device
sleep. Presence collection starts after deployment when students load a page.
The online row refreshes every minute and when the report tab becomes visible.
Network/database failures are displayed rather than reported as an empty list.

### Deployment

Before serving the new code, manually run
[latest_report_presence.sql](migrations/latest_report_presence.sql) in the
backend SQL editor. It targets `prod`; replace the schema and index-name prefix
if the deployment uses another `APP_SCHEMA`. The script is safe to rerun.

Alternatively, create the table using the deployment's `DATABASE_URL` and
`APP_SCHEMA`:

```powershell
.\venv\Scripts\python.exe -m flask --app app init-report-presence
```

Both options create only `student_presence` and its indexes; they
does not alter existing users or work records. Run it for each deployed schema.
Database sessions must use UTC to match existing work-list timestamp writes.
`tzdata` supplies IANA timezone data on Windows and systems without OS data.

Run isolated report regressions (no production records are read or changed):

```powershell
.\venv\Scripts\python.exe -m unittest discover -s tests -p test_latest_report.py
node --test .\tests\test_report_presence.js
```
