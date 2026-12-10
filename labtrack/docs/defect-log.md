# Defect log

Severity: S1 critical (data loss/security), S2 major (wrong behaviour, no workaround),
S3 minor (workaround exists), S4 cosmetic. Every product defect has a regression test that
was run against the unfixed code first (evidence/run2_regressions_before_fix.txt shows 22 failures).

| ID | Title | Sev | Found by (technique) | Investigator | Fix commit | Regression test(s) |
|----|-------|-----|------|------|------|------|
| DEF-01 | `POST /api/faults/{id}/status` returns 500 when status is a JSON list/object | S2 | Hypothesis fuzzing of write endpoints | Abdullahi | `fix(DEF-01,DEF-02)` | test_regressions::test_def01_* |
| DEF-02 | `POST /api/login` returns 500 when username/password are not strings | S2 | Hypothesis fuzzing | Abdullahi | `fix(DEF-01,DEF-02)` | test_def02_* |
| DEF-03 | Critical fault report not atomic: fault stored while equipment stays bookable | S1 | Fault injection (SQLite trigger) | Mohammed | `fix(DEF-03,04,05)` | test_reliability::test_critical_fault_report_is_atomic |
| DEF-04 | Maintenance completion not atomic | S2 | Fault injection | Mohammed | `fix(DEF-03,04,05)` | test_complete_maintenance_is_atomic |
| DEF-05 | Completing maintenance on out-of-service equipment returns 409 but has already saved "completed" | S2 | Scenario test from exploratory idea | Kirthan | `fix(DEF-03,04,05)` | test_def05_*, test_fix_logic::test_complete_maintenance_target_status |
| DEF-06 | `GET /api/bookings` unbounded, p95 523 ms at 80k bookings (budget 200 ms) | S3 | Performance experiment | Mohammed | `fix(DEF-06,11,12)` | test_def06_bookings_list_is_paginated, perf gate |
| DEF-07 | Page needs horizontal scrolling at 320 px (WCAG 1.4.10 Reflow) | S3 | Playwright reflow test | Nadiir | `fix(DEF-07)` | test_a11y::test_reflow_*, test_scrollable_tables_are_keyboard_reachable |
| DEF-08 | Browser users see raw JSON `{"error":"Not found"}` for a missing page | S3 | Exploratory session EX-S2 | Nadiir | `fix(DEF-08,09,10)` | test_def08_* |
| DEF-09 | 403 page unstyled with no navigation back | S4 | Exploratory session EX-S2 | Nadiir | `fix(DEF-08,09,10)` | test_def09_* |
| DEF-10 | Server clock is UTC but users enter UK local time: during BST bookings and overdue checks are an hour out | S2 | Exploratory session EX-S1 (date/time charter) | Kirthan | `fix(DEF-08,09,10)` | test_def10_clock_is_uk_local_time (4 DST cases) |
| DEF-11 | "Upcoming bookings" on detail page lists bookings that already ended | S4 | Exploratory session EX-S1 | Abdullahi | `fix(DEF-06,11,12)` | test_def11_*, test_fix_logic::test_active_after_* |
| DEF-12 | Search treats `%` and `_` as wildcards ("_" matches everything) | S3 | Exploratory session EX-S3 (input charter) | Kirthan | `fix(DEF-06,11,12)` | test_def12_*, test_escape_like |
| DEF-13 | New maintenance screen widened the page to 523 px at 320 px | S3 | Existing reflow regression test, during feature work (never reached main) | Nadiir | `feat(UI) ... fix(DEF-13)` | test_reflow_at_320px_has_no_horizontal_scroll |

## Root-cause analysis (summary)

**DEF-01/02 – missing type validation at the API boundary.** Diagnosed from the JSON log line,
which carried the request id, path and full traceback (`TypeError: unhashable type: 'list'` in
`update_fault_status`; `sqlite3.ProgrammingError` in `authenticate`). The AI-generated code
assumed JSON values would be strings. Fix: type checks before use. Defence in depth: the fuzz
test is now permanent, so any new endpoint gets the same check.

**DEF-03/04 – autocommit plus multiple statements.** `db.connect` sets `isolation_level=None`
(needed for the explicit `BEGIN IMMEDIATE` in bookings), so every other statement committed on
its own. A SQLite trigger was used to make the second write fail. Fix: an `atomic()` context
manager used by every multi-write operation, plus unit tests for nesting and rollback.

**DEF-05 – business rule gap plus ordering bug.** `complete_maintenance` saved "completed" and
then called the manual transition check, which (correctly) forbids out_of_service → available, so
it raised after writing. Fix agreed by the group: completion is a *system* transition. Equipment
goes to `available` unless an unresolved critical fault exists, in which case it stays out of service.

**DEF-06 – no pagination.** Linear growth confirmed across 4 data sizes. Fix: `limit` (1-500, default 100)
and `offset` parameters plus an `X-Total-Count` header; p95 at 20k equipment fell to 15 ms.

**DEF-07 – fixed-width flex nav and full-width tables.** Fix: wrapping nav, tables in focusable
`role="region"` scroll containers (WCAG allows 2-D scrolling for data tables), a single-column grid under 480 px.

**DEF-08/09 – global JSON error handlers.** Fix: route-based error responses (`/api/*` gets JSON,
everything else gets an HTML page using the site layout).

**DEF-10 – implicit timezone assumption.** `datetime-local` inputs have no timezone, and the server
compared them with UTC. Fix: `app/clock.uk_now()` (Europe/London), a "UK time" hint on the form,
and tests at the March 2026 DST change.

**DEF-13 – absolutely positioned screen-reader text.** The row buttons on the new maintenance and fault screens carry visually hidden context (`.sr-only`, `position:absolute`) so screen readers can tell "Start" buttons apart. Absolutely positioned elements escape an `overflow:auto` container unless it is itself positioned, so the hidden spans stretched the document. Diagnosed by measuring every element's bounding box at 320 px in Playwright: nothing visible overflowed, but `html.scrollWidth` was 523. Fix: `.table-wrap{position:relative}`. The DEF-07 regression test caught it before merge, which is evidence the regression suite works.

**DEF-11/12** – filter missing `end_time > now`; LIKE wildcards not escaped. Fixed and unit-tested.

## Test-side defects (found and fixed in our own tests)

| ID | Problem | Diagnosis | Fix |
|----|---------|-----------|-----|
| TD-01 | `test_web_booking_feedback` failed with 400 "Missing or invalid CSRF token" | The helper reused a CSRF token issued *before* login; login correctly rotates the session (session-fixation defence). This was a test bug, not a product bug | Helper fetches a fresh token after login |
| TD-02 | All axe tests errored | Our own Content-Security-Policy blocked axe's injected script, so a security control was interfering with the test tool | `bypass_csp=True` in the test browser context only |
| TD-03 | `test_api_never_returns_5xx` reported a 500 for `/api/login` only as an exception | Flask re-raises in TESTING mode | Fuzz fixture sets `PROPAGATE_EXCEPTIONS=False` so we observe the real HTTP status |

## Issues raised but not fixed (residual, see release decision)

| ID | Observation | Decision |
|----|-------------|----------|
| ISS-04 | `booked` was a manual status unrelated to real bookings | **Resolved in iteration 3**: group decided `booked` is system-managed (REQ-ST-02) |
| ISS-05 | Delete has no confirmation step | Deferred, low (CSP forbids inline JS; needs a confirm page) |
| ISS-06 | Deleting equipment cascades away its booking and fault history | Deferred: recommend soft delete (RISK-15) |
| ISS-07 | Existing bookings stay active when equipment goes under maintenance | Deferred: notify affected users (feature) |
