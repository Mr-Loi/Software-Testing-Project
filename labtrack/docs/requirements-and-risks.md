# Requirements, risk register and traceability

## 1. Requirements (derived from the assessment brief)

| ID | Area | Requirement |
|----|------|-------------|
| REQ-EQ-01 | Inventory | Admin can create equipment with asset tag (LAB-0000), name, location, description |
| REQ-EQ-02 | Inventory | Inputs validated: tag format/uniqueness, name and location 1-100 chars, description ≤ 500 |
| REQ-EQ-03 | Inventory | Admin can update equipment; status cannot be changed through update (mass-assignment guard) |
| REQ-EQ-04 | Inventory | Admin can delete equipment unless it has active/upcoming bookings or unresolved faults |
| REQ-EQ-05 | Inventory | Any user can search by name/tag/description, location and status |
| REQ-BK-01 | Booking | Staff and admin can book available/booked equipment |
| REQ-BK-02 | Booking | Overlapping active bookings on the same equipment are rejected; back-to-back allowed |
| REQ-BK-03 | Booking | Window rules: start not in past, end after start, 15 min ≤ duration ≤ 72 h, start ≤ 90 days ahead |
| REQ-BK-04 | Booking | Staff may hold at most 3 active (not yet ended) bookings; admin unlimited |
| REQ-BK-05 | Booking | Users cancel only their own future bookings; admin may cancel any |
| REQ-BK-06 | Booking | Equipment under maintenance or out of service cannot be booked |
| REQ-FT-01 | Faults | Any user can report a fault: description 10-1000 chars, severity low/medium/high/critical |
| REQ-FT-02 | Faults | A critical fault immediately takes equipment out of service |
| REQ-FT-03 | Faults | Technician/admin progress faults open → in_progress → resolved |
| REQ-MT-01 | Maintenance | Admin schedules maintenance (date not in past) |
| REQ-MT-02 | Maintenance | Admin assigns a technician (must have technician role) |
| REQ-MT-03 | Maintenance | Assigned technician/admin starts (→ under_maintenance) and completes (→ available) work |
| REQ-MT-04 | Maintenance | Tasks past their date and not completed/cancelled are flagged overdue |
| REQ-ST-01 | Status | Manual transitions follow the state machine in `services.TRANSITIONS` |
| REQ-ST-02 | Status | `booked` is set automatically while an active booking covers the current time and cleared afterwards; it cannot be set by hand |
| REQ-UR-01 | Roles | Permissions follow the role matrix (admin / technician / staff) |
| REQ-UR-02 | Roles | Authentication with hashed passwords and lockout after 5 failures for 15 min |
| REQ-UR-03 | Roles | Staff see only their own bookings |
| REQ-RP-01 | Reporting | Summary: equipment by status, availability %, open faults by severity, maintenance open/overdue/completed (30 days) |
| REQ-DM-01 | Data | Data persists across restarts (SQLite) |
| REQ-DM-02 | Data | Invalid input gives a handled 4xx with a message and field, never a 5xx |
| REQ-DM-03 | Data | Multi-step operations are atomic |
| REQ-UI-01 | Interface | Web UI meets WCAG 2.2 AA |
| REQ-UI-02 | Interface | Every workflow in REQ-EQ/BK/FT/MT can be completed in the browser, not only through the API |

## 2. Risk register (adaptive)

Score = Likelihood (1-5) × Impact (1-5). Re-scored after each test iteration, which is the
"adaptive risk model": evidence from each run moves effort to where risk actually is.

| ID | Risk | Iter 0 (plan) L×I | Iter 1 (after baseline run) | Iter 2 (after fixes) | Mitigating tests |
|----|------|------|------|------|------|
| RISK-01 | Double booking / race condition | 4×5=**20** | 2×5=10 (decision table + 20-thread race passed) | 1×5=5 (lock ordering now unit-tested) | test_booking_rules, test_reliability::concurrent, test_fix_logic::write_lock |
| RISK-02 | Unauthorised access / privilege escalation | 3×5=**15** | 1×5=5 (48-cell authz matrix, IDOR passed) | 1×5=5 | test_security::authorisation_matrix, idor |
| RISK-03 | Invalid status transitions | 3×4=12 | 2×4=8 | 1×4=4 | 16-cell transition matrix |
| RISK-04 | Overdue maintenance mis-identified (safety) | 3×4=12 | 2×4=8 | 2×4=8 (timezone fix) | test_is_overdue, DEF-10 tests |
| RISK-05 | Data inconsistency / partial writes | 2×5=10 | **4×5=20 ↑** (fault injection found DEF-03/04/05) | 1×5=5 | test_reliability atomic tests |
| RISK-06 | Injection / XSS | 2×5=10 | 1×5=5 | 1×5=5 | SQLi, stored XSS, SAST |
| RISK-07 | Report figures wrong | 2×3=6 | 2×3=6 | 1×3=3 | test_summary_report_*, rounding test |
| RISK-08 | Accessibility barriers | 3×3=9 | **4×3=12 ↑** (reflow failure DEF-07) | 1×3=3 | axe 10 pages, keyboard, reflow |
| RISK-09 | Performance degrades with data volume | 2×3=6 | **4×3=12 ↑** (523 ms p95, DEF-06) | 1×3=3 | perf_experiment + budget gate |
| RISK-10 | AI-generated code has untested defects | 4×4=**16** | **5×4=20 ↑** (fuzzing found 500s) | 2×4=8 | fuzzing, mutation testing |
| RISK-11 | Brute-force login | 3×4=12 | 1×4=4 | 1×4=4 | lockout boundary tests |
| RISK-12 | Date/time boundary and timezone errors | 3×3=9 | **4×4=16 ↑** (exploratory: UTC vs UK time, DEF-10) | 1×4=4 | BVA tests, DST tests |
| RISK-13 | Audit trail incomplete or wrong | n/a | 3×2=6 (new: found by mutation analysis) | 3×2=6 *residual* | partial asserts only |
| RISK-14 | "booked" status not linked to real bookings (requirement ambiguity) | n/a | 3×2=6 (new: exploratory) | 1×2=2 (resolved in iteration 3: system-managed status) | test_booking_status_sync |
| RISK-16 | Workflows only reachable through the API (markers and users test in a browser) | n/a | n/a | 1×4=4 (iteration 3: screens added) | test_web_screens |
| RISK-15 | Deleting equipment cascades away booking/fault history | n/a | 2×3=6 (new: exploratory) | 2×3=6 *residual* | test documents the behaviour |

How the model changed the plan: after iteration 1, RISK-05, RISK-10 and RISK-12 rose to the top,
so iteration 2 put effort into fault injection, fuzzing and timezone tests instead of adding
more permission tests (RISK-02 had already fallen to 5).

## 3. Traceability matrix (requirement → risk → tests → result)

| Requirement | Risks | Test evidence (file::test) | Technique | Result |
|------|------|------|------|------|
| REQ-EQ-01/02 | RISK-06 | unit/test_equipment_validation::test_asset_tag_partitions, test_name_length_boundaries, test_description_length_boundaries | EP, BVA | Pass |
| REQ-EQ-03 | RISK-02 | unit/test_equipment_validation::test_update_ignores_non_whitelisted_fields | Negative | Pass |
| REQ-EQ-04 | RISK-15 | unit/test_mutation_gaps::test_delete_equipment_rules; integration/test_api_workflows::test_cannot_delete_* | Decision table | Pass |
| REQ-EQ-05 | RISK-06 | unit/test_mutation_gaps::test_search_matches_each_column_independently; test_regressions::test_def12_* | EP | Pass (after DEF-12) |
| REQ-BK-02 | RISK-01 | unit/test_booking_rules::test_overlap_decision_table (D1-D9); property tests (Hypothesis); perf/test_reliability::test_concurrent_double_booking_prevented | Decision table, property-based, concurrency | Pass |
| REQ-BK-03 | RISK-12 | unit/test_booking_rules::test_duration_boundaries, test_start_time_relative_to_now, test_booking_horizon_boundary | BVA | Pass |
| REQ-BK-04 | RISK-02 | unit/test_booking_rules::test_staff_limit_*, test_admin_not_limited | EP | Pass |
| REQ-BK-05 | RISK-02 | unit/test_booking_rules::test_cancel_rules; security::test_idor_* | Negative, security | Pass |
| REQ-BK-06 | RISK-03 | unit/test_booking_rules::test_only_bookable_statuses | EP | Pass |
| REQ-FT-01 | RISK-10 | unit/test_status_faults_maintenance::test_fault_description_boundaries, test_invalid_severity | BVA, EP | Pass |
| REQ-FT-02 | RISK-05 | unit::test_fault_severity_effect_on_status; perf::test_critical_fault_report_is_atomic | Decision table, fault injection | Pass (after DEF-03) |
| REQ-FT-03 | RISK-03 | unit::test_fault_status_transitions; regression::test_def01_* | State transition | Pass (after DEF-01) |
| REQ-MT-01..03 | RISK-04, RISK-05 | unit::test_maintenance_lifecycle_*, test_assign_technician_persists_and_audits; regression::test_def05_*; test_fix_logic::test_complete_maintenance_target_status | State transition, decision table | Pass (after DEF-04/05) |
| REQ-MT-04 | RISK-04, RISK-12 | unit::test_is_overdue (7-row decision table); integration::test_overdue_maintenance_reported | Decision table, BVA | Pass |
| REQ-ST-01 | RISK-03 | unit::test_status_transition_matrix (16 cells) | State transition | Pass |
| REQ-UR-01 | RISK-02 | unit::test_permission_decision_table (39 cells); security::test_authorisation_matrix (48 cells) | Decision table | Pass |
| REQ-UR-02 | RISK-11 | unit::test_lockout_boundary; security::test_brute_force_lockout_via_api, test_session_rotated_on_login | BVA, security | Pass |
| REQ-UR-03 | RISK-02 | security::test_idor_staff_cannot_cancel_other_users_booking | Security | Pass |
| REQ-RP-01 | RISK-07 | unit::test_summary_report_counts, test_completed_in_last_30_days_boundary, test_availability_percentage_rounds_to_one_decimal | BVA, oracle | Pass |
| REQ-DM-01 | RISK-05 | integration::test_data_persists_across_app_restart | Integration | Pass |
| REQ-DM-02 | RISK-10 | integration::test_api_never_returns_5xx (9 endpoints × 60 fuzz cases) | Fuzzing | Pass (after DEF-01/02) |
| REQ-DM-03 | RISK-05 | perf::test_*_is_atomic; test_fix_logic::test_atomic_nested_joins_outer_transaction | Fault injection | Pass (after DEF-03/04) |
| REQ-ST-02 | RISK-14 | unit/test_booking_status_sync (window BVA, 8-row decision table, audit, idempotence); integration/test_web_screens::test_booked_status_appears_and_clears_with_time | BVA, decision table | Pass |
| REQ-UI-02 | RISK-16 | integration/test_web_screens (26 tests: edit, fault status, schedule/assign/start/complete, overdue filter, permissions, CSRF) | Functional, negative | Pass |
| REQ-UI-01 | RISK-08 | accessibility::test_axe_wcag_aa (19 page/role combinations), keyboard, focus, reflow, error identification, distinct button names | Automated + manual a11y | Pass (after DEF-07, DEF-13) |
