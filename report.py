"""Journal (JSON lines) and audit summary.

The journal is the plain log of everything that happened:
what went in, what was auto-executed, reviewed, escalated, failed.
The audit summary cross-checks the totals: the sum of what was
executed must be explainable from the source file, minus rejected
and escalated rows, plus the human fixes.
"""

import json
from datetime import datetime, timezone
from decimal import Decimal

from agent import parse_decimal


class Journal:
    def __init__(self, path):
        self.path = path
        self.file = open(path, "w", encoding="utf-8")

    def record(self, event, order_id=None, **details):
        entry = {"time": datetime.now(timezone.utc).isoformat(),
                 "event": event, "order_id": order_id}
        entry.update(details)
        self.file.write(json.dumps(entry, default=str) + "\n")
        self.file.flush()

    def close(self):
        self.file.close()


def _total_of(rows, key="total"):
    total = Decimal("0")
    for row in rows:
        value = parse_decimal(row.get(key, ""))
        if value is not None:
            total += value
    return total


def build_audit(source_rows, scored, executed_entries, rejected,
                escalated, fixed, failed):
    """Build the audit dict. Amounts are Decimals; JSON uses str()."""
    source_total = _total_of(source_rows)
    executed_total = _total_of(executed_entries)
    rejected_total = _total_of(rejected)
    escalated_total = _total_of(escalated)
    failed_total = _total_of(failed)
    fixes_delta = sum((Decimal(str(f["new_total"])) - Decimal(str(f["old_total"]))
                       for f in fixed), Decimal("0"))
    expected = (source_total - rejected_total - escalated_total
                - failed_total + fixes_delta)
    counts = {
        "rows_in_file": len(source_rows),
        "scored_auto": sum(1 for s in scored if s["decision"] == "auto"),
        "scored_review": sum(1 for s in scored if s["decision"] == "review"),
        "scored_escalate": sum(1 for s in scored if s["decision"] == "escalate"),
        "executed": len(executed_entries),
        "rejected_by_human": len(rejected),
        "escalated": len(escalated),
        "fixed_by_human": len(fixed),
        "failed_at_portal": len(failed),
    }
    disagreements = []
    for r in rejected:
        disagreements.append({"row_no": r["row_no"], "order_id": r["order_id"],
                              "kind": "rejected",
                              "reason": r["reason"], "total": str(r["total"])})
    for e in escalated:
        disagreements.append({"row_no": e["row_no"], "order_id": e["order_id"],
                              "kind": "escalated",
                              "reason": e["reason"], "total": str(e["total"])})
    for f in fixed:
        disagreements.append({"row_no": f["row_no"], "order_id": f["order_id"],
                              "kind": "fixed",
                              "reason": "human fix: " + ", ".join(
                                  "%s: %s -> %s" % (k, v[0], v[1])
                                  for k, v in f["changes"].items()),
                              "total": "%s -> %s" % (f["old_total"], f["new_total"])})
    for f in failed:
        disagreements.append({"row_no": f.get("row_no"), "order_id": f["order_id"],
                              "kind": "failed",
                              "reason": f["reason"],
                              "total": str(f.get("total", ""))})
    return {
        "counts": counts,
        "totals": {
            "source_file_total": str(source_total),
            "executed_total": str(executed_total),
            "rejected_total": str(rejected_total),
            "escalated_total": str(escalated_total),
            "failed_total": str(failed_total),
            "human_fixes_delta": str(fixes_delta),
            "expected_executed_total": str(expected),
            "totals_matched": expected == executed_total,
        },
        "disagreements": disagreements,
    }


def write_audit(path, audit):
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(audit, handle, indent=2, default=str)
