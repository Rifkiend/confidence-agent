"""Human review queue.

Rows the agent is unsure about (score 60-89) wait here.
A human can approve, reject, or fix-and-approve each one.
Every decision is recorded, including demo-mode decisions.

A decision is a dict:
    {"row_no": int, "order_id": str, "action": "approve" | "reject" |
     "fix_and_approve", "fixes": {field: value}, "reviewer": str,
     "note": str}
"""

from agent import AUTO_THRESHOLD, score_row


def describe(item):
    """One readable line for a queued row: score plus why it is unsure."""
    row = item["row"]
    failed = [c for c in item["checks"] if not c["passed"]]
    reasons = "; ".join(c["detail"] for c in failed)
    return ("row %(row_no)s | %(order_id)s | %(customer)s | "
            "score %(score)s | %(reasons)s" % {
                "row_no": item["row_no"],
                "order_id": row.get("order_id", ""),
                "customer": row.get("customer", "") or "(no name)",
                "score": item["score"],
                "reasons": reasons,
            })


def review_interactive(queued):
    """Ask a human about each queued row, one by one."""
    decisions = []
    for item in queued:
        print("\n" + describe(item))
        print("  row data: %s" % item["row"])
        while True:
            try:
                answer = input("  [a]pprove / [r]eject / [f]ix-and-approve / [s]kip? "
                               ).strip().lower()
            except EOFError:
                answer = "s"
            if answer in ("a", "approve"):
                decisions.append({"row_no": item["row_no"],
                                  "order_id": item["row"].get("order_id", ""),
                                  "action": "approve", "fixes": {},
                                  "reviewer": "human",
                                  "note": "approved as-is"})
                break
            if answer in ("r", "reject"):
                decisions.append({"row_no": item["row_no"],
                                  "order_id": item["row"].get("order_id", ""),
                                  "action": "reject", "fixes": {},
                                  "reviewer": "human",
                                  "note": "rejected by human"})
                break
            if answer in ("f", "fix"):
                raw = input("  fixes as field=value, comma separated "
                            "(e.g. total=80.00, date=2026-12-04): ").strip()
                fixes = {}
                for part in raw.split(","):
                    part = part.strip()
                    if "=" in part:
                        key, value = part.split("=", 1)
                        fixes[key.strip()] = value.strip()
                decisions.append({"row_no": item["row_no"],
                                  "order_id": item["row"].get("order_id", ""),
                                  "action": "fix_and_approve", "fixes": fixes,
                                  "reviewer": "human",
                                  "note": "fixed by human, then approved"})
                break
            if answer in ("s", "skip"):
                decisions.append({"row_no": item["row_no"],
                                  "order_id": item["row"].get("order_id", ""),
                                  "action": "skip", "fixes": {},
                                  "reviewer": "human",
                                  "note": "left in queue"})
                break
            print("  please type a, r, f or s.")
    return decisions


def review_demo(queued, fixes, reject_rows):
    """Deterministic demo decisions. Labelled DEMO, not a real human.

    fixes: {row_no: {field: value}} — corrections a human would type.
    reject_rows: {row_no} — rows the human would refuse to enter.
    Any queued row without an entry is skipped (left in the queue).
    """
    decisions = []
    for item in queued:
        row_no = item["row_no"]
        order_id = item["row"].get("order_id", "")
        if row_no in reject_rows:
            decisions.append({"row_no": row_no, "order_id": order_id,
                              "action": "reject", "fixes": {},
                              "reviewer": "demo-auto-review",
                              "note": "demo: rejected (duplicate, never enter twice)"})
        elif row_no in fixes:
            decisions.append({"row_no": row_no, "order_id": order_id,
                              "action": "fix_and_approve",
                              "fixes": dict(fixes[row_no]),
                              "reviewer": "demo-auto-review",
                              "note": "demo: fixed, then approved"})
        else:
            decisions.append({"row_no": row_no, "order_id": order_id,
                              "action": "skip", "fixes": {},
                              "reviewer": "demo-auto-review",
                              "note": "demo: no instruction, left in queue"})
    return decisions


def apply_fix(item, decision):
    """Apply a fix-and-approve decision and re-score the row.

    Returns (fixed_row, new_score). The caller executes the row only
    if the new score reaches the auto threshold.
    """
    fixed = dict(item["row"])
    fixed.update(decision.get("fixes", {}))
    rescored = score_row(fixed, is_duplicate=False)
    return fixed, rescored["score"]
