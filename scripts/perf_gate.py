"""CI quality gate: fail if any endpoint's p95 latency exceeds the budget."""
import json
import sys

path = sys.argv[1] if len(sys.argv) > 1 else "evidence/performance/results.json"
data = json.load(open(path))
budget = data["budget_ms"]
bad = [r for r in data["results"] if r["p95"] is None or r["p95"] > budget]
for r in data["results"]:
    flag = "FAIL" if r in bad else "ok"
    print(f"[{flag}] n={r['n_equipment']:>6} {r['endpoint']:<40} p95={r['p95']} ms (budget {budget})")
sys.exit(1 if bad else 0)
