# Threat model (STRIDE) and security testing (owner: Nadiir)

Assets: equipment and booking records, user accounts and sessions, audit log.
Trust boundary: browser/API client ⇄ Flask app ⇄ SQLite file.
Actors: anonymous user, authenticated staff (least privilege), technician, admin, attacker holding a staff account.

| ID | STRIDE | Threat | Control in LabTrack | Test(s) | Result |
|----|--------|--------|---------------------|---------|--------|
| T-01 | Elevation of privilege | Staff calls admin-only endpoints directly | `api_requires` + central PERMISSIONS matrix | security::test_authorisation_matrix (12 endpoints × 4 identities = 48 cases) | Pass |
| T-02 | Information disclosure / tampering | IDOR: cancel or read another user's booking by id | Ownership check in `cancel_booking`; staff list filtered by user | test_idor_staff_cannot_cancel_other_users_booking | Pass |
| T-03 | Tampering | SQL injection through search or login | Parameterised queries throughout | test_sql_injection_in_search (4 payloads), test_sql_injection_in_login; bandit B608 triage | Pass |
| T-04 | Tampering | Stored XSS in fault description | Jinja2 autoescaping; CSP `default-src 'self'` | test_stored_xss_is_escaped | Pass |
| T-05 | Spoofing | Password guessing | Lockout after 5 failures for 15 min; hashed passwords (scrypt) | test_lockout_boundary (4/5/14 min/15 min+1 s), test_brute_force_lockout_via_api | Pass |
| T-05b | Information disclosure | Username enumeration via error message | Identical message for unknown user vs wrong password; dummy hash for timing | test_login_error_does_not_reveal_whether_user_exists | Pass (timing not measured, see limitations) |
| T-06 | Spoofing | Session fixation | `session.clear()` on login | test_session_rotated_on_login, test_logout_invalidates_session | Pass |
| T-07 | Tampering | CSRF on HTML forms | Per-session token checked on every non-API POST; SameSite=Lax cookie; API requires a JSON body | test_csrf_required_for_web_forms | Pass |
| T-08 | Information disclosure | Stack traces in error responses | Generic 500 handler returns only a request id | test_server_errors_do_not_leak_stack_traces | Pass |
| T-09 | Spoofing | Open redirect after login (`?next=`) | `_safe_next` accepts only relative paths | test_no_open_redirect_after_login (3 cases) | Pass |
| T-10 | Denial of service | Huge request bodies; unbounded list responses | MAX_CONTENT_LENGTH 64 KB; pagination (DEF-06) | test_oversized_request_rejected; perf gate | Pass after DEF-06 |
| T-11 | Denial of service | Malformed JSON crashes handlers (500s) | Type validation | Fuzzing (DEF-01/02) | Pass after fix |
| T-12 | Repudiation | User denies having changed a record | audit_log written for every write | Partial asserts (RISK-13 residual) | Partial |
| T-13 | Tampering | Clickjacking | X-Frame-Options DENY, CSP frame-ancestors 'none' | test_security_headers_present | Pass |

## Static analysis triage

| Tool | Finding | Triage |
|------|---------|--------|
| bandit B608 (×3) | "Possible SQL injection" where SQL strings are concatenated | **False positive.** Concatenated fragments come only from code literals (`_booking_filters`, column whitelist in `validate_equipment`); every value is a bound `?` parameter. Confirmed by the injection tests. Annotated `# nosec B608` with justification, not disabled globally |
| ruff S608 | Same pattern | Same triage |
| pip-audit | No known vulnerabilities in Flask 3.1.3 and dependencies | Re-run on every CI build |

## Security limitations (honest residual risk)
- No HTTPS/`Secure` cookie flag in dev config (must be set behind TLS in production).
- Lockout is per account, so an attacker can lock out a known user (DoS trade-off); there is no IP rate limiting.
- Timing-based username enumeration was mitigated by design but not measured statistically.
- No DAST tool (for example OWASP ZAP) was run against a deployed instance; security testing is test-suite and SAST based.
