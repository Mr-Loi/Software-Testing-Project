#!/usr/bin/env bash
# Usage: bash scripts/create_github_issues.sh <kirthan> <abdullahi> <nadiir> <mohammed>
set -euo pipefail
K="${1:?kirthan username}"; A="${2:?abdullahi username}"; N="${3:?nadiir username}"; M="${4:?mohammed username}"
for l in "requirement:0e8a16" "risk:fbca04" "defect:d73a4a" "test:1d76db" "ci:5319e7" "security:b60205" "a11y:0052cc" "performance:c2e0c6" "feature:bfd4f2"; do
  gh label create "${l%%:*}" --color "${l##*:}" --force >/dev/null
done
issue() { gh issue create --title "$1" --label "$2" --assignee "$3" --body "$4" >/dev/null && echo "created: $1"; }

# Kirthan: Q1 unit/component
issue "Q1: unit tests for booking rules (BVA, decision table, property-based)" "test,requirement" "$K" "REQ-BK-02..04. RISK-01, RISK-12"
issue "Q1: equipment validation (EP/BVA) and status state machine" "test,requirement" "$K" "REQ-EQ-01..05, REQ-ST-01"
issue "Q1: faults, maintenance, overdue and report rules" "test,requirement" "$K" "REQ-FT-*, REQ-MT-*, REQ-RP-01"
issue "Q1: mutation analysis of services.py" "test" "$K" "Run mutmut in CI, classify survivors, add tests. docs/mutation-analysis.md"
issue "Feature: booked status follows real bookings (ISS-04)" "feature" "$K" "REQ-ST-02, RISK-14"

# Abdullahi: Q2 functional/integration
issue "Q2: functional workflow tests (API)" "test,requirement" "$A" "tests/integration/test_api_workflows.py, persistence across restart"
issue "Q2: web interface integration tests" "test" "$A" "tests/integration/test_web.py, CSRF, role redirects"
issue "Q2: fuzz all write endpoints (no 5xx)" "test" "$A" "tests/integration/test_robustness_fuzz.py, REQ-DM-02, RISK-10"
issue "Q2: regression tests for every defect" "test" "$A" "tests/integration/test_regressions.py (all members add their own)"
issue "Q2: traceability matrix requirements -> risks -> tests" "requirement" "$A" "docs/requirements-and-risks.md section 3"

# Nadiir: Q3 exploratory/usability/accessibility + CI + release decision
issue "Q3: exploratory sessions EX-S1..S3" "test" "$N" "Charters in docs/exploratory-and-accessibility.md"
issue "Q3: accessibility WCAG 2.2 AA (axe + keyboard + reflow)" "test,a11y" "$N" "REQ-UI-01, RISK-08"
issue "Feature: complete every workflow in the browser" "feature" "$N" "REQ-UI-02, RISK-16"
issue "CI pipeline: static, unit, integration+coverage, a11y, perf, mutation" "ci" "$N" "Nadiir leads; Kirthan unit+mutation stages, Abdullahi integration stage, Mohammed static+perf stages"
issue "Release decision" "test" "$N" "docs/release-decision.md"

# Mohammed: Q4 non-functional
issue "Q4: threat model (STRIDE) and security test suite" "test,security" "$M" "RISK-02, RISK-06, RISK-11. docs/threat-model.md"
issue "Q4: reliability (concurrency + fault injection)" "test" "$M" "REQ-DM-03, RISK-01, RISK-05"
issue "Q4: performance experiment + p95 budget gate" "test,performance" "$M" "RISK-09"
issue "Q4: observability + adaptive risk register" "risk" "$M" "app/observability.py, docs/requirements-and-risks.md section 2"

issue "DEF-01 500 on non-string fault status" "defect" "$A" "Found by fuzzing. Repro: POST /api/faults/1/status {\"status\": []}"
issue "DEF-02 500 on non-string login credentials" "defect" "$A" "Found by fuzzing. Repro: POST /api/login {\"username\": []}"
issue "DEF-03 Critical fault report not atomic" "defect" "$M" "Found by fault injection"
issue "DEF-04 Maintenance completion not atomic" "defect" "$M" "Found by fault injection"
issue "DEF-05 Completing maintenance on out-of-service equipment returns 409 after saving" "defect" "$K" "Scenario test; business rule decided by group"
issue "DEF-06 /api/bookings unbounded (523 ms p95)" "defect,performance" "$M" "Performance experiment"
issue "DEF-07 Horizontal scroll at 320px (WCAG 1.4.10)" "defect,a11y" "$N" "Reflow test"
issue "DEF-08 Raw JSON shown for missing pages in browser" "defect" "$N" "Exploratory EX-S2"
issue "DEF-09 Unstyled 403 page" "defect" "$N" "Exploratory EX-S2"
issue "DEF-10 UTC clock vs UK local input" "defect" "$K" "Exploratory EX-S1, investigated with BVA on DST"
issue "DEF-11 Past bookings listed as upcoming" "defect" "$A" "Exploratory EX-S1, functional test on detail page"
issue "DEF-12 Search treats % and _ as wildcards" "defect" "$K" "Exploratory EX-S3"
issue "DEF-13 New screen widened page at 320px" "defect,a11y" "$N" "Caught by reflow regression test during feature work"
issue "ISS-06 Deleting equipment removes history (soft delete)" "risk" "$M" "RISK-15, residual"
