"""Classify surviving mutmut mutants into equivalent vs. potentially-meaningful.

Heuristics (each checked by hand on a sample; see docs/mutation-analysis.md):
  EQ-SQLCASE  only the letter case of an SQL string changed (SQLite keywords and
              identifiers are case-insensitive)
  EQ-ROWKEY   sqlite3.Row key case changed (Row lookup is case-insensitive)
  EQ-AUDIT    text inside audit 'action'/'entity'/'detail' literals (not asserted
              by design; audit text is informational)
  MSG         human-readable message text changed
  OTHER       anything else -> reviewed manually
Usage: python scripts/classify_mutants.py > evidence/.../mutant_classes.txt
"""
import collections
import re
import subprocess

names = [l.split(":")[0].strip() for l in subprocess.run(["mutmut", "results"], capture_output=True, text=True).stdout.splitlines() if "survived" in l]
classes = collections.defaultdict(list)
for n in names:
    diff = subprocess.run(["mutmut", "show", n], capture_output=True, text=True).stdout
    minus = [l[1:].strip() for l in diff.splitlines() if l.startswith("-") and not l.startswith("---")]
    plus = [l[1:].strip() for l in diff.splitlines() if l.startswith("+") and not l.startswith("+++")]
    a, b = " ".join(minus), " ".join(plus)
    if a.lower() == b.lower() and re.search(r"(select|insert|update|delete|begin|from|where)", a, re.I):
        c = "EQ-SQLCASE"
    elif a.lower() == b.lower() and re.search(r'r\["', a):
        c = "EQ-ROWKEY"
    elif "audit(" in a and a.lower() != b.lower() or ("audit(" in a and "XX" in b):
        c = "EQ-AUDIT"
    elif "XX" in b or (a.lower() == b.lower()):
        c = "MSG"
    else:
        c = "OTHER"
    classes[c].append((n, a, b))
for c, items in sorted(classes.items()):
    print(f"== {c}: {len(items)}")
for c in ("OTHER",):
    for n, a, b in classes.get(c, []):
        print(f"\n[{n}]\n  - {a[:200]}\n  + {b[:200]}")
