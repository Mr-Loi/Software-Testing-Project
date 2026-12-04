"""CI quality gate for mutation testing.

Reads `mutmut results --all true` output from stdin and fails the build if the
raw mutation score falls below the threshold. Raw score is used in CI because
classifying equivalents needs human review (docs/mutation-analysis.md).
Usage: mutmut results --all true | python scripts/mutation_gate.py 85
"""
import collections
import sys

threshold = float(sys.argv[1]) if len(sys.argv) > 1 else 85.0
counts = collections.Counter(line.rsplit(":", 1)[1].strip() for line in sys.stdin if ": " in line)
total = sum(counts.values())
score = 100 * counts["killed"] / total if total else 0
print(f"mutants={total} killed={counts['killed']} survived={counts['survived']} "
      f"no_tests={counts['no tests']} score={score:.1f}% (threshold {threshold}%)")
sys.exit(0 if score >= threshold else 1)
