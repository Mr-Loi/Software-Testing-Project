# Test strategy and plan (shared)

## Objectives
1. Show the system meets REQ-* (docs/requirements-and-risks.md), prioritised by risk score.
2. Find defects in code early (RISK-10).
3. Make an evidence-based release decision.

## Levels and types (Q1-Q4)
| Level/type | What | Tools | Owner |
|---|---|-|---|
| Q1 Unit/component | services.py and auth.py in isolation against in-memory SQLite, with a frozen clock | pytest, Hypothesis | Kirthan |
| Q2 Functional/integration | HTTP API and HTML views through the Flask test client against a temp-file DB; restart persistence; fuzzing | pytest, Hypothesis | Abdullahi |
| Q3 Exploratory/usability/a11y | charters, screenshots, axe-core, keyboard and reflow checks in Chrome | Playwright, axe-core | Nadiir |
| Q4 Non-functional | security (STRIDE), concurrency, fault injection, SAST, dependency audit | pytest, bandit, pip-audit, ruff | Mohammed |
| Q4 Performance | latency experiment, budget gate | custom scripts | Mohammed |
| CI pipeline | pipeline design, quality gates | Nadiir |
| Test effectiveness | coverage, mutation analysis | pytest-cov, mutmut | Kirthan |

## Test design techniques
- **Equivalence partitioning**: asset-tag classes, severities, roles, booking-limit partitions.
- **Boundary value analysis**: name 0/1/100/101; fault description 9/10/1000/1001; duration 14/15 min and 72 h ± 1 min; horizon 90 days ± 1 min; lockout at the 5th failure and at 14 min / 15 min + 1 s; overdue at today ± 1 day; 30-day report window ± 1 min; DST change at 01:00 UTC.
- **Decision tables**: booking overlap (D1-D9), permissions (13 actions × 3 roles), fault severity × status, overdue (date × status), maintenance completion target status.
- **State transition**: full 4 × 4 equipment status matrix including invalid transitions; fault and maintenance lifecycles.
- **Property-based**: overlap symmetry, reflexivity, back-to-back, and a brute-force "shared minute" oracle.
- **Fuzzing**: random JSON to 9 write endpoints, asserting no 5xx.
- **Fault injection, concurrency, performance experiments**: see performance-reliability-observability.md.

## Test environment and data
Python 3.12/3.13, SQLite, Chrome. The clock is frozen at Mon 16 Nov 2026 09:00 (UK) for
determinism. Each test gets a fresh database; `app/seed.py` provides demo data for exploratory
and accessibility runs. Fast password hashing is used in tests only (`LABTRACK_HASH_METHOD`).

## Entry and exit criteria
- **Entry:** app starts, seed runs, and the static stage passes.
- **Exit (release gates):** all tests pass; branch coverage ≥ 90%; mutation raw score ≥ 85%;
  no open S1/S2 defects; 0 axe violations; p95 ≤ 200 ms; bandit/pip-audit clean.

## Iterations
| Iteration | Activity                                                                                                                         | Outcome |
|---|----------------------------------------------------------------------------------------------------------------------------------|---|
| 0 | Baseline app; risk register v0                                                                                                   | 1 commit |
| 1 | Full test suite against the baseline                                                                                             | 5 failing tests, 61.2% mutation score, 523 ms p95 |
| 2 | Mutation-driven tests; exploratory sessions; regression tests written first                                                      | 85.5% mutation score, 12 defects confirmed |
| 3 | Fixes 91.3% mutation score                                                                                                       |
| 4 | Feature completion: browser screens for every workflow, system-managed booked status (ISS-04); DEF-13 caught by regression suite | 449/449 pass, 86.0% / 91.4% mutation score |
