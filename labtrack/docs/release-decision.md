# Release decision — v1.1 (after fixes)

**Decision: CONDITIONAL GO** for a pilot in one department's teaching labs. **NO-GO** for
university-wide production until conditions C1-C3 are met.

## Evidence
| Gate | Threshold | Result |
|---|---|---|
| Automated tests | 100% pass | 449 / 449 pass (unit 267, integration 85, security 67, a11y 23, perf/reliability 7) |
| Branch coverage | ≥ 90% | 96% overall, 95% without browser tests (services.py 99%) |
| Mutation score (services.py) | ≥ 85% raw | 86.0% raw, 91.4% excluding 96 equivalent mutants |
| SAST / dependencies | no medium+ findings | bandit clean after triage (3 false positives justified); pip-audit clean |
| Accessibility | 0 axe violations, manual checks pass | 0 violations on 19 page/role combinations; reflow, keyboard, focus, error checks pass |
| Performance | p95 ≤ 200 ms at 20k equipment | worst endpoint 47 ms |
| Open defects | no open S1/S2 | 0 open; 13 fixed with regression tests |

## Residual risks accepted for the pilot
- RISK-13 audit trail only partially verified (81 surviving audit mutants).
- RISK-15 deletion removes history (ISS-06).
- Security: no DAST, no TLS config, no IP rate limiting; lockout can be abused for DoS.
- Accessibility not validated with screen-reader users.
- SQLite single-file database: fine for a pilot, but not for many concurrent writers.

## Conditions before full rollout
- **C1** Implement soft delete (ISS-06).
- **C2** Deploy behind HTTPS with `SESSION_COOKIE_SECURE`, and run an OWASP ZAP baseline scan.
- **C3** Screen-reader walkthrough (NVDA + VoiceOver) of the booking and fault journeys.
