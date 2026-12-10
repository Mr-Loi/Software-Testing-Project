# Performance, reliability and observability

Owner: Mohammed (E1 concurrency, E2 fault injection, E3 latency experiment, performance gate, observability).

## E1 Concurrency experiment (RISK-01)
*Hypothesis:* the booking conflict check is vulnerable to a check-then-act race.
*Method:* N threads (2, 8, 20), each with its own SQLite connection, wait on a barrier and then
book the identical slot (`tests/performance/test_reliability.py`).
*Result:* exactly 1 success and N-1 conflicts in all 3 configurations; exactly 1 row in the DB.
*Interpretation:* `BEGIN IMMEDIATE` serialises writers before the check. Mutation run 4 showed
that changing it to a deferred `BEGIN` survived the unit suite, so a unit test now asserts the
lock statement order (test_fix_logic::test_booking_takes_write_lock_before_conflict_check).

## E2 Fault-injection experiment (RISK-05)
*Method:* install a SQLite trigger that raises `ABORT` on the second write of a multi-step operation.
*Result (baseline):* `report_fault` left an open critical fault while the equipment stayed
"available" (**DEF-03**); `complete_maintenance` left the task "completed" (**DEF-04**).
*After fix:* both roll back completely.
*E2b:* a held exclusive lock (busy timeout 200 ms) gives a handled 500 with a request id, and the
next request succeeds, so the app recovers without a restart.

## E3 Latency experiment (RISK-09)
*Method:* `scripts/perf_experiment.py` seeds N equipment with 4 bookings each (N = 100, 1k, 5k, 20k)
and times 30-40 calls per endpoint in-process. Budget: p95 ≤ 200 ms.

| Endpoint (p95 ms) | 100 | 1k | 5k | 20k (80k bookings) |
|---|---:|---:|---:|---:|
| GET /api/bookings (before DEF-06) | 2.0 | 24.5 | 126.8 | **523.1** ✗ |
| GET /api/bookings (after, limit 100) | 1.6 | 2.5 | 7.4 | 15.2 ✓ |
| GET /api/equipment?q= | 1.3 | 1.6 | 7.9 | 40.0 ✓ |
| GET /api/reports/summary | 1.1 | 1.4 | 4.9 | 14.1 ✓ |
| POST booking | 4.1 | 3.5 | 3.5 | 2.7 ✓ |

*Iteration 3 (booked-status sync on every request):* the first version scanned all equipment and raised single-item GET p95 at 20k from about 1 ms to 18 ms. Rewriting it to start from bookings active now, with a new `idx_bookings_active` index, brought it to 0.9 ms; worst endpoint is now search at 47 ms.

*Interpretation:* only the unbounded list grew linearly enough to breach the budget. Search is
also linear (LIKE with a leading wildcard cannot use an index) and is the next risk at around
100k items. CI runs the 1k and 5k sizes with `scripts/perf_gate.py` as a quality gate.
*Limitations:* in-process Flask test client (no network, no WSGI server, single process), so the
figures are relative rather than production predictions. No load test with concurrent HTTP clients
(for example Locust) was done.

## Observability used for diagnosis
- Every request is logged as one JSON line: request id, method, path, status, latency in ms, user.
- Exceptions are logged with their traceback against the same request id; the 500 response returns
  only the request id (T-08), so a user report can be matched to the log line.
- `X-Request-ID` is accepted from the caller and echoed back for end-to-end correlation (test_health_and_request_id).
- `/metrics` exposes per-route counts, error counts and p50/p95 latency; `/health` checks the DB.

Worked example (DEF-01): the fuzz failure gave a payload; the JSON log line for that request id
contained `TypeError: unhashable type: 'list'` at `services.py update_fault_status`, which located
the root cause without a debugger (see evidence/run1_baseline/integration_run1.txt).
