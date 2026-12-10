# Mutation testing summary (mutmut 3.8.1, target app/services.py, unit tests only)

| Run | Trigger | Mutants | Killed | Survived | No tests | Raw score |
|-----|---------|--------:|-------:|---------:|---------:|----------:|
| 1 | Baseline unit suite (181 tests) | 1409 | 863 | 471 | 75 | 61.2% |
| 2 | + test_mutation_gaps.py G1-G5 (214 tests) | 1409 | 1135 | 274 | 0 | 80.6% |
| 3 | + run-2 OTHER survivors (229 tests) | 1409 | 1205 | 204 | 0 | 85.5% |
| 4 | After defect fixes (code grew; same 229 unit tests) | 1531 | 1276 | 239 | 16 | 83.3% |
| 5 | + tests/unit/test_fix_logic.py (244 tests) | 1531 | 1319 | 212 | 0 | 86.2% |
| 6 | After booked-status feature (267 tests) | 1630 | 1402 | 228 | 0 | 86.0% |

Run-3 survivor classes (scripts/classify_mutants.py, spot-checked by hand):
- EQ-SQLCASE 53 + EQ-ROWKEY 21: equivalent (SQLite keywords/identifiers and sqlite3.Row keys are case-insensitive)
- OTHER 6: 3 equivalent (`required=None` vs `False` are both falsy; `params += [...]` vs `= [...]` when params is empty), 3 accepted (message text / audit detail)
- EQ-AUDIT 79: audit-log argument/text mutations. Accepted risk: audit content is only partly asserted.
- MSG 45: user-facing message wording. Accepted: asserting every string makes tests brittle.

Adjusted score excluding the 77 equivalent mutants: 1205 / 1332 = **90.5%**.

## Runs 4-5 (after defect fixes)
Run 4 showed the score *drop* to 83.3% because the fix code (atomic(), pagination,
active_after filter, DEF-05 completion rule) was only covered by integration tests,
and mutmut runs the unit suite. Most significant survivor: `atomic(conn, immediate=True)`
-> `immediate=False`. That mutant reintroduces the double-booking race, and only the
threaded reliability test (not in the mutation run) would catch it. A unit test now
traces the SQL and asserts `BEGIN IMMEDIATE` precedes the conflict SELECT.

Final (run 5): 1319 killed / 1531. Equivalent: EQ-SQLCASE 63 + EQ-ROWKEY 21 + 3 OTHER = 87.
Adjusted score = 1319 / 1444 = **91.3%**. Remaining 125 non-equivalent survivors are
audit-log text/arguments (81), message wording (41) and 3 message/detail OTHERs:
accepted and recorded as residual risk RISK-13 (audit trail content only partially verified).

## Run 6 (after the booked-status feature)
The new `sync_booking_status` and `list_users` code produced no meaningful survivors: its
boundary and decision-table tests were written with the feature. Equivalent: EQ-SQLCASE 72 +
EQ-ROWKEY 21 + 3 OTHER = 96. Adjusted score = 1402 / 1534 = **91.4%**.
