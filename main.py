"""Run the confidence-gated automation agent end to end.

Flow: load CSV -> score each row -> auto-execute the confident rows
-> human review for the unsure rows -> journal + audit report.

Usage:
    python3 main.py               # interactive human review
    python3 main.py --auto-review # demo mode: scripted review decisions
    python3 main.py --delay 0.5   # faster pace (default 1.0 seconds)
"""

import argparse
import csv
import os
import time
from decimal import Decimal

from agent import AUTO_THRESHOLD, parse_decimal, score_batch
from bot import Bot
from portal import SimulatedPortal
from report import Journal, build_audit, write_audit
from review import apply_fix, describe, review_demo, review_interactive

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# Demo-mode review decisions (labelled DEMO, not a real human).
# Keyed by CSV row number. A real human would type these fixes in.
DEMO_FIXES = {
    5: {"customer": "Ayu Lestari"},        # missing customer name
    6: {"product_code": "SKU-1001"},       # wrong code
    7: {"date": "2026-12-04"},             # unreadable date
    10: {"total": "80.00"},                # total did not match the lines
    11: {"qty": "1", "total": "10.00"},    # qty 0 is not a real order
    14: {"qty": "2", "total": "60.00"},    # negative qty
}
DEMO_REJECT_ROWS = {9}  # duplicate of row 2: never enter the same order twice


def load_csv(path):
    with open(path, newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def total_of(row):
    value = parse_decimal(row.get("total", ""))
    return value if value is not None else Decimal("0")


def main():
    parser = argparse.ArgumentParser(description="Confidence-gated automation agent (demo)")
    parser.add_argument("--auto-review", action="store_true",
                        help="demo mode: apply scripted review decisions, no prompts")
    parser.add_argument("--delay", type=float, default=1.0,
                        help="seconds between bot actions (default 1.0)")
    parser.add_argument("--data", default=os.path.join(BASE_DIR, "data", "orders.csv"))
    parser.add_argument("--out", default=os.path.join(BASE_DIR, "output"))
    args = parser.parse_args()

    started = time.time()
    os.makedirs(args.out, exist_ok=True)
    journal = Journal(os.path.join(args.out, "journal.jsonl"))

    rows = load_csv(args.data)
    journal.record("run_started", None, rows=len(rows),
                   mode="demo-auto-review" if args.auto_review else "interactive",
                   delay=args.delay)
    print("Loaded %d rows from %s" % (len(rows), args.data))

    # 1. Score every row.
    scored = score_batch(rows)
    row_no_of = {s["row"]["order_id"]: s["row_no"] for s in scored}
    row_by_id = {s["row"]["order_id"]: s["row"] for s in scored}
    auto = [s for s in scored if s["decision"] == "auto"]
    queued = [s for s in scored if s["decision"] == "review"]
    escalated = [s for s in scored if s["decision"] == "escalate"]
    for item in scored:
        failed = [c["detail"] for c in item["checks"] if not c["passed"]]
        journal.record("row_scored", item["row"].get("order_id", ""),
                       row_no=item["row_no"], score=item["score"],
                       decision=item["decision"], failed=failed)
    print("Scored: %d auto, %d review, %d escalate"
          % (len(auto), len(queued), len(escalated)))

    # 2. The bot executes only the auto-approved rows, at a fixed pace.
    # ORD-003 fails once with a temporary portal error on purpose, so
    # the retry + backoff path is exercised deterministically.
    portal = SimulatedPortal(transient_fail_once={"ORD-003"})
    bot = Bot(portal, delay=args.delay, log=journal.record)
    print("\n-- auto-executing %d confident rows (delay %.1fs) --" % (len(auto), args.delay))
    auto_results = bot.execute([s["row"] for s in auto])
    executed = list(portal.accepted.values())
    failed = []
    for result in auto_results:
        journal.record("auto_result", result["order_id"],
                       status=result["status"], attempts=result["attempts"],
                       reason=result["reason"])
        print("  %(order_id)s: %(status)s after %(attempts)s attempt(s) (%(reason)s)"
              % result)
        if result["status"] == "failed":
            failed.append({"row_no": row_no_of.get(result["order_id"]),
                           "order_id": result["order_id"],
                           "reason": result["reason"],
                           "total": total_of(row_by_id.get(result["order_id"], {}))})

    # 3. Human review for the unsure rows.
    rejected, fixed = [], []
    escalated_items = [{
        "row_no": s["row_no"],
        "order_id": s["row"].get("order_id", ""),
        "reason": "; ".join(c["detail"] for c in s["checks"] if not c["passed"]),
        "total": total_of(s["row"]),
    } for s in escalated]
    for item, esc in zip(escalated, escalated_items):
        journal.record("escalated", item["row"].get("order_id", ""),
                       row_no=item["row_no"], score=item["score"],
                       reason=esc["reason"])
    if queued:
        print("\n-- human review queue (%d rows) --" % len(queued))
        for item in queued:
            print(describe(item))
        if args.auto_review:
            print("DEMO MODE: review decisions are scripted, not a real human.")
            decisions = review_demo(queued, DEMO_FIXES, DEMO_REJECT_ROWS)
        else:
            decisions = review_interactive(queued)
        for item, decision in zip(queued, decisions):
            order_id = item["row"].get("order_id", "")
            journal.record("review_decision", order_id, row_no=item["row_no"],
                           action=decision["action"], reviewer=decision["reviewer"],
                           fixes=decision.get("fixes"), note=decision.get("note"))
            if decision["action"] == "reject":
                rejected.append({"row_no": item["row_no"], "order_id": order_id,
                                 "reason": decision.get("note", "rejected by human"),
                                 "total": total_of(item["row"])})
                print("  row %s (%s): rejected, not entered"
                      % (item["row_no"], order_id))
                continue
            if decision["action"] == "skip":
                escalated_items.append({"row_no": item["row_no"], "order_id": order_id,
                                        "reason": "left in review queue",
                                        "total": total_of(item["row"])})
                print("  row %s (%s): skipped, left in queue"
                      % (item["row_no"], order_id))
                continue
            if decision["action"] == "fix_and_approve":
                fixed_row, new_score = apply_fix(item, decision)
                journal.record("row_rescored", order_id, row_no=item["row_no"],
                               new_score=new_score)
                if new_score < AUTO_THRESHOLD:
                    escalated_items.append({
                        "row_no": item["row_no"], "order_id": order_id,
                        "reason": "still below auto threshold after fix (score %s)" % new_score,
                        "total": total_of(fixed_row)})
                    print("  row %s (%s): fix was not enough (score %s), escalated"
                          % (item["row_no"], order_id, new_score))
                    continue
                changes = {k: (item["row"].get(k, ""), v)
                           for k, v in decision["fixes"].items()}
                fixed.append({"row_no": item["row_no"], "order_id": order_id,
                              "changes": changes,
                              "old_total": str(total_of(item["row"])),
                              "new_total": str(total_of(fixed_row))})
                entry = fixed_row
            else:  # approve as-is
                entry = dict(item["row"])
            result = bot.execute([entry])[0]
            journal.record("review_result", order_id, row_no=item["row_no"],
                           status=result["status"], attempts=result["attempts"],
                           reason=result["reason"])
            print("  row %s (%s): %s after %s attempt(s) (%s)"
                  % (item["row_no"], order_id, result["status"],
                     result["attempts"], result["reason"]))
            if result["status"] == "failed":
                failed.append({"row_no": item["row_no"], "order_id": order_id,
                               "reason": result["reason"],
                               "total": total_of(entry)})
    executed = list(portal.accepted.values())

    # 4. Journal + audit report.
    audit = build_audit(rows, scored, executed, rejected, escalated_items,
                        fixed, failed)
    write_audit(os.path.join(args.out, "audit.json"), audit)
    duration = time.time() - started
    journal.record("run_finished", None, seconds=round(duration, 2),
                   counts=audit["counts"], totals_matched=audit["totals"]["totals_matched"])
    journal.close()

    print("\n-- audit --")
    print("counts: %s" % audit["counts"])
    print("totals: %s" % audit["totals"])
    print("disagreements:")
    for d in audit["disagreements"]:
        print("  row %s %s (%s): %s" % (d["row_no"], d["order_id"], d["kind"], d["reason"]))
    print("\nRun took %.1f seconds for %d portal submissions "
          "(pace: %.1fs between actions)." % (duration, portal.submissions, args.delay))
    print("Journal: %s" % os.path.join(args.out, "journal.jsonl"))
    print("Audit:   %s" % os.path.join(args.out, "audit.json"))


if __name__ == "__main__":
    main()
