# Exploratory, usability and accessibility testing (owner: Nadiir)

## Approach
Session-based exploratory testing: 3 time-boxed charters (≈30 min each) using the seeded demo
data, recorded with screenshots (`scripts/exploratory_capture.py` → `evidence/exploratory/`).
Findings that pointed to a defect were turned into an automated regression test **before** fixing.

| Session | Charter | Notes and findings |
|---|---|---|
| EX-S1 | Explore booking dates and times as a staff user, looking for boundary and timezone confusion | `datetime-local` gives no timezone and the server compared with UTC, so in BST users would be an hour out (**DEF-10**). The "Upcoming bookings" table showed bookings that had already ended (**DEF-11**). The status dropdown offers a manual "booked" that does not reflect real bookings (ISS-04) |
| EX-S2 | Explore navigation and error states as each role | Visiting a deleted item showed raw JSON (**DEF-08**). Staff opening /maintenance got an unstyled 403 page with no way back (**DEF-09**). Dashboard wording "0 overdue of 1 open" is slightly ambiguous (noted) |
| EX-S3 | Explore search and free-text inputs with unusual characters (`%`, `_`, quotes, HTML, emoji) | `_` matched every item (**DEF-12**). HTML in descriptions is escaped correctly. Emoji are stored and shown correctly |

## Accessibility testing
Standard: WCAG 2.2 AA. Tooling: Playwright driving headless Chrome plus axe-core 4.14
(rule tags wcag2a, wcag2aa, wcag21a, wcag21aa, wcag22aa), plus targeted manual-style checks automated in Playwright.

| Check | WCAG | Pages/cases | Result |
|---|---|---|---|
| axe-core automated scan | multiple | 19 page/role combinations (admin, technician, staff) + login | 0 violations (raw JSON in evidence/run3_after_fix/accessibility) |
| Skip link is first tab stop and works | 2.4.1 | dashboard | Pass |
| Visible focus indicator | 2.4.7 | form controls | Pass (3 px outline) |
| Booking completed with keyboard only | 2.1.1 | equipment detail | Pass |
| Errors identified in text and announced (`role="alert"`) | 3.3.1, 4.1.3 | fault form | Pass |
| Reflow at 320 CSS px without horizontal page scroll | 1.4.10 | 4 pages | **Fail → DEF-07 → Pass** |
| Scrollable table regions keyboard-reachable | 2.1.1 | maintenance | Pass (added with the DEF-07 fix) |
| Scheduling form errors identified and announced | 3.3.1 | maintenance (admin) | Pass |
| Row buttons have distinct accessible names | 2.4.6, 4.1.2 | faults | Pass (`.sr-only` context) |
| Reflow after new screens | 1.4.10 | maintenance | **Fail → DEF-13 → Pass** |

Form fields have programmatic labels, invalid fields set `aria-invalid` and `aria-describedby`,
and tables use `<th scope="col">`.

**Limitations.** Automated tools find roughly a third to a half of WCAG issues. We did not test
with a real screen reader (NVDA/VoiceOver) or with disabled users; colour contrast was checked
only by axe's computed-style rule; usability findings come from two testers who know the system.
These are recorded as residual risk.
