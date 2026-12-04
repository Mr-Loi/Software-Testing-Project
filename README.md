# LabTrack: Laboratory Equipment and Maintenance Management System

CPS6002 Software Testing and Quality Assurance, Assessment 2. Group: Nadiir Mahamed, Mohammed and Kirthan.

LabTrack is the *system under test*: a Flask + SQLite web app with a JSON API and an accessible HTML UI
covering equipment inventory, bookings, fault reporting, maintenance scheduling, status transitions,
three user roles and summary reporting.

## Quick start
```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
flask --app run seed          # demo users + equipment
flask --app run run           # http://127.0.0.1:5000
```
Demo logins (local only): `admin / Admin#2026`, `tech1 / Tech#2026`, `staff1 / Staff#2026`.

## Running the tests
```bash
pytest -m "not a11y"                              # everything except browser tests (~10 s)
pytest -m unit | integration | security | perf | regression
python -m playwright install chromium && pytest -m a11y      # accessibility (Chrome)
pytest --cov=app --cov-branch --cov-report=html               # coverage
python scripts/perf_experiment.py --sizes 100 1000 5000       # latency experiment
mutmut run && mutmut results                                  # mutation testing (Linux/macOS/WSL)
```
On Windows, mutmut needs WSL; everything else runs natively. `tzdata` is installed for the UK clock.

## Repository layout
```
app/            application (services.py = business rules, api.py, web.py, auth.py, clock.py, observability.py)
tests/unit      Q1  EP, BVA, decision tables, state transitions, Hypothesis properties, mutation-gap tests
tests/integration Q2 API/web workflows, persistence, fuzzing, regression tests per defect
tests/accessibility Q3 Playwright + axe-core (WCAG 2.2 AA), keyboard, reflow
tests/security  Q4  STRIDE-derived security tests
tests/performance Q4 concurrency, fault injection, recovery
scripts/        perf experiment, perf/mutation gates, exploratory capture, mutant classifier, issue creation
docs/           strategy, requirements + adaptive risk register + traceability, threat model, defect log,
                exploratory/a11y, performance/reliability/observability, mutation analysis, release decision,
                AI usage, team workflow
evidence/       raw outputs: run1_baseline (before fixes), run2 regressions-before-fix, run3_after_fix,
                mutation runs 1-5, static analysis, exploratory screenshots, local CI run
.github/workflows/ci.yml  5-stage pipeline with quality gates
```

## Results at a glance (run 3, after fixes)
393 tests pass · branch coverage 94.6% · mutation score 86.2% raw / 91.3% adjusted ·
0 axe violations · worst p95 40 ms at 20k items · 12 defects found, fixed and regression-tested.
