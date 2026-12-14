"""Web control panel for the confidence-gated automation agent.

A small dashboard for the person who checks the bot's work. It runs
on the operator's own computer, on localhost only, using only the
Python standard library (http.server). No network, no external files,
all styling inline, no JavaScript. All data is dummy.

Start it:
    python3 dashboard.py            # http://127.0.0.1:8765
    python3 dashboard.py --port 8000 --delay 0.5

Then open the address in a browser. The command-line version
(python3 main.py) still works exactly as before.

DESIGN PLAN (Frontend Design skill, two-pass process)
Subject: an operations control panel for a non-technical office/admin
operator running data-entry automation. Visual cues from paperwork,
ledgers, checklists, rubber stamps, work orders — not generic SaaS.
Tokens: Paper #FFFFFF, Desk #E9E9E7, Ledger ink #1E3A5F, Stamp red
#A63A2B, Ledger green #2E6B4F, Amber #9A6B0F. Type: Georgia serif for
the title and section headings (ledger-heading voice), system sans
for body and data. Layout: one sheet of paper, left-aligned, sections
divided by 2px ink rules like form sections; ledger table with ruled
rows; review items as checklist rows with a thick amber left border.
The one memorable element is the confidence verdict rendered as a
rubber stamp (bordered, slight tilt, sentence case). Everything else
is quiet. Buttons say exactly what happens ("Approve row", "Reject
row", "Fix and enter row") and keep one name through the flow. No
motion, no shadows, no gradients, no cards. Decorations removed per
Chanel's rule: no paper texture, no decorative form-number header,
no all-caps stamp text, no monospace amounts, no stat cards.
"""

import argparse
import csv
import html
import os
import threading
import time
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from agent import AUTO_THRESHOLD, parse_decimal, score_batch
from bot import Bot
from portal import SimulatedPortal
from report import Journal, build_audit, write_audit
from review import apply_fix

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_PORT = 8765
FIX_FIELDS = ("customer", "product_code", "qty", "unit_price", "total", "date")
FIELD_LABELS = {
    "customer": "Customer",
    "product_code": "Product code",
    "qty": "Qty",
    "unit_price": "Unit price",
    "total": "Total",
    "date": "Date",
}

# One status lifecycle for every row. The key is stored with a short
# detail line; the label, summary wording, and marker color all come
# from this table so the column and the summary can never disagree.
# The summary order puts finished work first, then work that still
# needs a person, then the exceptions a handover must call out.
STATUS_INFO = {
    "waiting": ("Waiting to run", "ink"),
    "waiting-review": ("Needs you", "amber"),
    "entered": ("Entered", "green"),
    "fixed": ("Fixed and entered", "green"),
    "rejected": ("Rejected", "red"),
    "failed": ("Failed", "red"),
    "escalated": ("Blocked", "red"),
}
STATUS_SUMMARY_ORDER = (
    "entered", "fixed", "waiting-review", "waiting",
    "rejected", "failed", "escalated",
)

CSS = """
* { box-sizing: border-box; }
body { margin: 0; background: #E9E9E7; color: #222222;
  font-family: system-ui, -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
  font-size: 15px; line-height: 1.55; }
.sheet { max-width: 980px; margin: 28px auto; background: #FFFFFF; padding: 28px 36px 40px; }
h1 { font-family: Georgia, "Times New Roman", serif; color: #1E3A5F;
  font-size: 30px; line-height: 1.2; margin: 0 0 4px; }
h2 { font-family: Georgia, "Times New Roman", serif; color: #1E3A5F;
  font-size: 21px; margin: 0 0 10px; }
p { margin: 0 0 12px; }
a { color: #1E3A5F; }
section { border-top: 2px solid #1E3A5F; padding-top: 18px; margin-top: 28px; }
.batch-line { color: #1E3A5F; margin: 0 0 14px; }
.intro { max-width: 72ch; }
.strip { border-top: 2px solid #1E3A5F; border-bottom: 2px solid #1E3A5F;
  padding: 10px 0; margin: 18px 0 0; }
.flash { border-left: 4px solid #2E6B4F; background: #EDF3EE;
  padding: 10px 14px; margin: 0 0 18px; }
.flash.err { border-left-color: #A63A2B; background: #F7ECE9; }
.stamp { display: inline-block; border: 2px solid currentColor; border-radius: 4px;
  padding: 1px 8px; font-weight: 700; font-size: 13px;
  transform: rotate(-1.2deg); white-space: nowrap; }
.stamp.ok { color: #2E6B4F; }
.stamp.need { color: #9A6B0F; }
.stamp.stop { color: #A63A2B; }
.table-wrap { overflow-x: auto; }
table { border-collapse: collapse; width: 100%; }
th, td { text-align: left; padding: 7px 8px; border-bottom: 1px solid #D8D8D4;
  vertical-align: top; }
th { color: #1E3A5F; font-weight: 600; }
td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; }
ul.reasons { margin: 4px 0 0; padding-left: 18px; list-style: square; }
.status-summary { margin: 0 0 12px; }
.status-count { white-space: nowrap; }
.status-cell { min-width: 168px; }
.status-marker { display: inline-block; width: 10px; height: 10px;
  margin-right: 7px; vertical-align: -1px; }
.status-marker.ink { background: #1E3A5F; }
.status-marker.amber { background: #9A6B0F; }
.status-marker.green { background: #2E6B4F; }
.status-marker.red { background: #A63A2B; }
.status-label { font-weight: 650; }
.status-detail { display: block; margin: 2px 0 0 17px; color: #5A5A55;
  font-size: 13px; line-height: 1.4; }
.queue-item { border-left: 4px solid #9A6B0F; border-bottom: 1px solid #D8D8D4;
  padding: 12px 0 14px 16px; margin-bottom: 14px; }
.queue-item.done { border-left-color: #2E6B4F; }
.queue-head { font-weight: 700; color: #1E3A5F; margin-bottom: 4px; }
.fix-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 10px; margin: 10px 0; }
.fix-grid label { display: block; font-size: 13px; color: #1E3A5F; margin-bottom: 3px; }
input[type="text"], input[type="number"] { font: inherit; padding: 7px 9px;
  border: 1px solid #9AA5B1; border-radius: 4px; width: 100%; }
.btn { font: inherit; cursor: pointer; border-radius: 4px; padding: 8px 14px;
  border: 2px solid #1E3A5F; background: #1E3A5F; color: #fff; font-weight: 600; }
.btn:hover { filter: brightness(0.93); }
.btn.ghost { background: #fff; color: #1E3A5F; }
.btn.danger { background: #fff; color: #A63A2B; border-color: #A63A2B; }
.btn.go { background: #2E6B4F; border-color: #2E6B4F; }
.btn-row { display: flex; gap: 10px; flex-wrap: wrap; align-items: center; margin-top: 10px; }
.btn-row form { margin: 0; }
.note { color: #1E3A5F; }
:focus-visible { outline: 3px solid #1E3A5F; outline-offset: 2px; }
pre { background: #F4F4F2; padding: 14px; overflow-x: auto; font-size: 13px; }
@media (max-width: 640px) {
  .sheet { padding: 20px 18px 28px; margin: 0 auto; }
  .fix-grid { grid-template-columns: 1fr 1fr; }
}
"""


def esc(value):
    return html.escape(str(value), quote=True)


def load_csv(path):
    with open(path, newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def total_of(row):
    value = parse_decimal(row.get("total", ""))
    return value if value is not None else Decimal("0")


def retry_phrase(attempts):
    retries = max(0, int(attempts or 1) - 1)
    if retries == 1:
        return "after 1 retry"
    if retries > 1:
        return "after %s retries" % retries
    return ""


def entered_detail(attempts, actor):
    retry = retry_phrase(attempts)
    if actor == "bot":
        return "Entered by the bot %s" % retry if retry else "Entered by the bot"
    return "Approved by you, entered %s" % retry if retry else "Approved by you"


def corrected_detail(changed, attempts):
    labels = [FIELD_LABELS[name].lower() for name in FIX_FIELDS if name in changed]
    if len(labels) == 1:
        fields = labels[0]
    elif len(labels) == 2:
        fields = "%s and %s" % tuple(labels)
    else:
        fields = "%s, and %s" % (", ".join(labels[:-1]), labels[-1])
    detail = "%s corrected by you" % fields.capitalize()
    retry = retry_phrase(attempts)
    if retry:
        detail += ", entered %s" % retry
    return detail


def sentence_detail(text):
    text = str(text or "").strip()
    if text:
        return text[0].upper() + text[1:]
    return text


class DashboardState:
    """Holds one batch, its scores, the bot, and the review decisions."""

    def __init__(self, data_path, out_dir, delay):
        self.data_path = data_path
        self.out_dir = out_dir
        self.delay = float(delay)
        self.lock = threading.Lock()
        self._journal = None
        self.flash = ""
        self.flash_err = False
        self.reset()

    def reset(self):
        if self._journal is not None:
            try:
                self._journal.close()
            except Exception:
                pass
        os.makedirs(self.out_dir, exist_ok=True)
        self._journal = Journal(os.path.join(self.out_dir, "journal.jsonl"))
        self.journal = self._journal
        self.rows = load_csv(self.data_path)
        self.scored = score_batch(self.rows)
        self.portal = SimulatedPortal(transient_fail_once={"ORD-003"})
        self.bot = Bot(self.portal, delay=self.delay, log=self.journal.record)
        self.status = {}
        self.rejected = []
        self.fixed = []
        self.failed = []
        self.escalated = []
        self.bot_has_run = False
        self.last_run = None
        self.journal.record("run_started", None, rows=len(self.rows),
                            mode="dashboard", delay=self.delay)
        for item in self.scored:
            failed = [c["detail"] for c in item["checks"] if not c["passed"]]
            self.journal.record("row_scored", item["row"].get("order_id", ""),
                                row_no=item["row_no"], score=item["score"],
                                decision=item["decision"], failed=failed)
            if item["decision"] == "auto":
                self.status[item["row_no"]] = ("waiting", "Ready for the bot")
            elif item["decision"] == "review":
                self.status[item["row_no"]] = ("waiting-review", "Bot runs first")
            else:
                reason = "; ".join(c["detail"] for c in item["checks"]
                                   if not c["passed"])
                self.status[item["row_no"]] = ("escalated", "Needs a person")
                self.escalated.append({
                    "row_no": item["row_no"],
                    "order_id": item["row"].get("order_id", ""),
                    "reason": reason, "total": total_of(item["row"])})
                self.journal.record("escalated", item["row"].get("order_id", ""),
                                    row_no=item["row_no"], score=item["score"],
                                    reason=reason)
        self._write_audit()

    def current_audit(self):
        return build_audit(self.rows, self.scored,
                           list(self.portal.accepted.values()),
                           self.rejected, self.escalated, self.fixed,
                           self.failed)

    def _write_audit(self):
        write_audit(os.path.join(self.out_dir, "audit.json"),
                    self.current_audit())

    def run_bot(self, delay):
        """Enter every confident row that is still waiting. Returns run info."""
        with self.lock:
            if delay is not None:
                self.delay = max(0.0, min(10.0, float(delay)))
                self.bot.delay = self.delay
            pending = [s for s in self.scored
                       if s["decision"] == "auto"
                       and self.status[s["row_no"]][0] == "waiting"]
            started = time.time()
            results = self.bot.execute([s["row"] for s in pending])
            entered = 0
            # Match results to rows by position, NOT by order_id: the same
            # order_id can appear twice in a batch (row 9 duplicates row 2),
            # and a dict keyed by order_id would point at the wrong row.
            for item, result in zip(pending, results):
                order_id = result["order_id"]
                self.journal.record("auto_result", order_id,
                                    status=result["status"],
                                    attempts=result["attempts"],
                                    reason=result["reason"])
                if result["status"] == "accepted":
                    self.status[item["row_no"]] = (
                        "entered", entered_detail(result["attempts"], "bot"))
                    entered += 1
                else:
                    self.status[item["row_no"]] = (
                        "failed", sentence_detail(result["reason"]))
                    self.failed.append({
                        "row_no": item["row_no"], "order_id": order_id,
                        "reason": result["reason"],
                        "total": total_of(item["row"])})
            for item in self.scored:
                if self.status[item["row_no"]][0] == "waiting-review":
                    self.status[item["row_no"]] = (
                        "waiting-review", "Waiting for your decision")
            seconds = round(time.time() - started, 1)
            self.bot_has_run = True
            self.last_run = {"seconds": seconds,
                             "submitted": self.portal.submissions,
                             "entered": entered, "delay": self.delay,
                             "tried": len(results)}
            self._write_audit()
            return self.last_run

    def review_row(self, row_no, action, submitted):
        """Apply one human decision. Returns (ok, message)."""
        with self.lock:
            item = next((s for s in self.scored if s["row_no"] == row_no), None)
            if item is None:
                return False, "No such row."
            if not self.bot_has_run:
                return False, ("Run the bot first. The review list opens "
                               "after the bot has run.")
            if self.status[row_no][0] != "waiting-review":
                return False, "That row is not waiting for review any more."
            order_id = item["row"].get("order_id", "")
            if action == "reject":
                self.journal.record("review_decision", order_id, row_no=row_no,
                                    action="reject", reviewer="human (dashboard)",
                                    fixes={}, note="rejected by human")
                self.rejected.append({
                    "row_no": row_no, "order_id": order_id,
                    "reason": "rejected by human", "total": total_of(item["row"])})
                first_row = next(
                    (s["row_no"] for s in self.scored
                     if s["row_no"] < row_no
                     and s["row"].get("order_id", "") == order_id), None)
                detail = ("Duplicate of row %s, not entered" % first_row
                          if first_row else "Not entered")
                self.status[row_no] = ("rejected", detail)
                self._write_audit()
                return True, "Row %s rejected. It will not be entered." % order_id
            if action == "approve":
                self.journal.record("review_decision", order_id, row_no=row_no,
                                    action="approve", reviewer="human (dashboard)",
                                    fixes={}, note="approved as-is")
                entry = dict(item["row"])
                result = self.bot.execute([entry])[0]
                self.journal.record("review_result", order_id, row_no=row_no,
                                    status=result["status"],
                                    attempts=result["attempts"],
                                    reason=result["reason"])
                if result["status"] == "accepted":
                    self.status[row_no] = (
                        "entered", entered_detail(result["attempts"], "human"))
                    self._write_audit()
                    return True, "Row %s entered." % order_id
                self.status[row_no] = (
                    "failed", sentence_detail(result["reason"]))
                self.failed.append({"row_no": row_no, "order_id": order_id,
                                    "reason": result["reason"],
                                    "total": total_of(entry)})
                self._write_audit()
                return False, ("Row %s could not be entered: %s. It is listed "
                               "under failed rows." % (order_id, result["reason"]))
            if action == "fix":
                changed = {k: v for k, v in submitted.items()
                           if item["row"].get(k, "") != v}
                if not changed:
                    return False, ("Nothing changed. Edit a field first, "
                                   "then choose 'Fix and enter row'.")
                decision = {"row_no": row_no, "order_id": order_id,
                            "action": "fix_and_approve", "fixes": changed,
                            "reviewer": "human (dashboard)",
                            "note": "fixed by human, then approved"}
                self.journal.record("review_decision", order_id, row_no=row_no,
                                    action="fix_and_approve",
                                    reviewer="human (dashboard)",
                                    fixes=changed,
                                    note="fixed by human, then approved")
                fixed_row, new_score = apply_fix(item, decision)
                self.journal.record("row_rescored", order_id, row_no=row_no,
                                    new_score=new_score)
                if new_score < AUTO_THRESHOLD:
                    self.escalated.append({
                        "row_no": row_no, "order_id": order_id,
                        "reason": ("still below the pass mark after fix "
                                   "(score %s)" % new_score),
                        "total": total_of(fixed_row)})
                    self.status[row_no] = (
                        "escalated",
                        "Fix was not enough, score %s" % new_score)
                    self._write_audit()
                    return False, ("Row %s is still below the pass mark after "
                                   "the fix (score %s), so it is blocked."
                                   % (order_id, new_score))
                changes = {k: (item["row"].get(k, ""), v)
                           for k, v in changed.items()}
                self.fixed.append({
                    "row_no": row_no, "order_id": order_id, "changes": changes,
                    "old_total": str(total_of(item["row"])),
                    "new_total": str(total_of(fixed_row))})
                result = self.bot.execute([fixed_row])[0]
                self.journal.record("review_result", order_id, row_no=row_no,
                                    status=result["status"],
                                    attempts=result["attempts"],
                                    reason=result["reason"])
                if result["status"] == "accepted":
                    self.status[row_no] = (
                        "fixed", corrected_detail(changed, result["attempts"]))
                    self._write_audit()
                    return True, "Row %s fixed and entered." % order_id
                self.status[row_no] = (
                    "failed", sentence_detail(result["reason"]))
                self.failed.append({"row_no": row_no, "order_id": order_id,
                                    "reason": result["reason"],
                                    "total": total_of(fixed_row)})
                self._write_audit()
                return False, ("Row %s could not be entered: %s. It is listed "
                               "under failed rows." % (order_id, result["reason"]))
            return False, "Unknown action."


def verdict_stamp(decision):
    """Confidence verdict as a rubber stamp: bordered, tilted, sentence case."""
    if decision == "auto":
        return '<span class="stamp ok">Enters itself</span>'
    if decision == "review":
        return '<span class="stamp need">Needs you</span>'
    return '<span class="stamp stop">Blocked</span>'


def failed_checks_html(item):
    failed = [c for c in item["checks"] if not c["passed"]]
    if not failed:
        return "All checks passed."
    lines = "".join("<li>%s</li>" % esc(c["detail"]) for c in failed)
    return '<ul class="reasons">%s</ul>' % lines


def status_marker_html(status_key):
    color = STATUS_INFO[status_key][1]
    return '<span class="status-marker %s" aria-hidden="true"></span>' % color


def status_cell_html(state, row_no):
    status_key, detail = state.status[row_no]
    label = STATUS_INFO[status_key][0]
    detail_html = ('<span class="status-detail">%s</span>' % esc(detail)
                   if detail else "")
    return ('<td class="status-cell">%s<span class="status-label">%s</span>%s</td>'
            % (status_marker_html(status_key), esc(label), detail_html))


def render_status_summary(state):
    counts = {}
    for status_key, _detail in state.status.values():
        counts[status_key] = counts.get(status_key, 0) + 1
    parts = []
    for status_key in STATUS_SUMMARY_ORDER:
        count = counts.get(status_key, 0)
        if not count:
            continue
        label = STATUS_INFO[status_key][0]
        if parts:
            label = label[0].lower() + label[1:]
        parts.append('<span class="status-count">%s%s %s</span>' % (
            status_marker_html(status_key), esc(label), count))
    return ('<p class="status-summary"><strong>Status now:</strong> %s.</p>'
            % ", ".join(parts))


def render_batch_table(state):
    rows_html = []
    for item in state.scored:
        row = item["row"]
        rows_html.append(
            "<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td>"
            "<td class=\"num\">%s</td><td class=\"num\">%s</td>"
            "<td class=\"num\">%s</td><td>%s</td>"
            "<td><strong>%s</strong><br>%s</td><td>%s</td>%s</tr>" % (
                item["row_no"], esc(row.get("order_id", "")),
                esc(row.get("customer", "") or "(no name)"),
                esc(row.get("product_code", "")),
                esc(row.get("qty", "")), esc(row.get("unit_price", "")),
                esc(row.get("total", "")), esc(row.get("date", "")),
                item["score"], verdict_stamp(item["decision"]),
                failed_checks_html(item),
                status_cell_html(state, item["row_no"])))
    return (
        '<div class="table-wrap"><table>'
        "<tr><th>Row</th><th>Order</th><th>Customer</th><th>Code</th>"
        "<th class=\"num\">Qty</th><th class=\"num\">Price</th>"
        "<th class=\"num\">Total</th><th>Date</th><th>Confidence</th>"
        "<th>What the checks found</th><th>Status</th></tr>"
        "%s</table></div>" % "".join(rows_html))


def render_review_queue(state):
    waiting = [s for s in state.scored
               if state.status[s["row_no"]][0] == "waiting-review"]
    if not state.bot_has_run:
        return ("<p class=\"note\">Run the bot first. The review list opens "
                "after the bot has run.</p>")
    if not waiting:
        return "<p>Nothing waiting. Every unsure order has been decided.</p>"
    parts = []
    for item in waiting:
        row = item["row"]
        fields = "".join(
            '<div><label for="f-%s-%s">%s</label>'
            '<input type="text" id="f-%s-%s" name="%s" value="%s"></div>' % (
                item["row_no"], name, FIELD_LABELS[name],
                item["row_no"], name, name, esc(row.get(name, "")))
            for name in FIX_FIELDS)
        parts.append(
            '<div class="queue-item">'
            '<div class="queue-head">Row %s: %s, %s, score %s</div>'
            "%s"
            '<div class="btn-row">'
            '<form method="post" action="/review">'
            '<input type="hidden" name="row_no" value="%s">'
            '<input type="hidden" name="action" value="approve">'
            '<button class="btn go" type="submit">Approve row</button></form>'
            '<form method="post" action="/review">'
            '<input type="hidden" name="row_no" value="%s">'
            '<input type="hidden" name="action" value="reject">'
            '<button class="btn danger" type="submit">Reject row</button></form>'
            "</div>"
            '<form method="post" action="/review">'
            '<input type="hidden" name="row_no" value="%s">'
            '<input type="hidden" name="action" value="fix">'
            '<div class="fix-grid">%s</div>'
            '<button class="btn" type="submit">Fix and enter row</button>'
            "</form></div>" % (
                item["row_no"], esc(row.get("order_id", "")),
                esc(row.get("customer", "") or "(no name)"), item["score"],
                failed_checks_html(item),
                item["row_no"], item["row_no"], item["row_no"], fields))
    return "".join(parts)


def render_counts(state):
    counts = state.current_audit()["counts"]
    count_rows = [
        ("Orders in this file", counts["rows_in_file"]),
        ("Enter themselves", counts["scored_auto"]),
        ("Need you", counts["scored_review"]),
        ("Blocked", counts["scored_escalate"]),
        ("Entered", counts["executed"]),
        ("Rejected by you", counts["rejected_by_human"]),
        ("Fixed by you", counts["fixed_by_human"]),
        ("Failed", counts["failed_at_portal"]),
    ]
    return ('<div class="table-wrap"><table>%s</table></div>' % "".join(
        "<tr><td>%s</td><td class=\"num\">%s</td></tr>" % (label, value)
        for label, value in count_rows))


def render_totals(state):
    totals = state.current_audit()["totals"]
    total_rows = [
        ("Source file total", totals["source_file_total"]),
        ("Entered total", totals["executed_total"]),
        ("Rejected total", totals["rejected_total"]),
        ("Blocked total", totals["escalated_total"]),
        ("Failed total", totals["failed_total"]),
        ("Human fixes", totals["human_fixes_delta"]),
        ("Expected entered total", totals["expected_executed_total"]),
    ]
    matched = ("Yes, the totals match." if totals["totals_matched"]
               else "No, the totals do not match. Check the list below.")
    return (
        '<div class="table-wrap"><table>%s</table></div>'
        "<p><strong>Totals match:</strong> %s</p>" % (
            "".join("<tr><td>%s</td><td class=\"num\">%s</td></tr>" % (label, value)
                    for label, value in total_rows),
            esc(matched)))


def render_disagreements(state):
    disagreements = state.current_audit()["disagreements"]
    if not disagreements:
        return "<p>No disagreements.</p>"
    items = "".join(
        "<li>Row %s, %s, %s: %s (%s)</li>" % (
            d["row_no"], esc(d["order_id"]), esc(d["kind"]),
            esc(d["reason"]), esc(d["total"]))
        for d in disagreements)
    return "<ul class=\"reasons\">%s</ul>" % items


def render_dashboard(state):
    audit = state.current_audit()
    counts = audit["counts"]
    flash = ""
    if state.flash:
        cls = "flash err" if state.flash_err else "flash"
        flash = '<div class="%s">%s</div>' % (cls, esc(state.flash))
        state.flash = ""
        state.flash_err = False
    if state.last_run:
        run_line = ("Last run: %s entered out of %s tried, in %s seconds "
                    "(%s seconds between entries)."
                    % (state.last_run["entered"], state.last_run["tried"],
                       state.last_run["seconds"], state.last_run["delay"]))
    else:
        run_line = "Not run yet."
    return (
        "<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        "<title>Order entry: bot and human review</title>"
        "<style>%s</style></head><body><div class=\"sheet\">"
        "<h1>Order entry</h1>"
        "<p class=\"batch-line\">Batch: data/orders.csv. 15 orders, all dummy data.</p>"
        "<p class=\"intro\">A bot types orders into the system. For each order "
        "the agent gives a confidence score out of 100. Orders it is sure "
        "about (90 or more) go in by themselves. Orders it is unsure about "
        "(60 to 89) wait here for you to check. Orders that look risky "
        "(below 60) are blocked and never sent in. The bot waits between "
        "entries on purpose, so it never overloads the system.</p>"
        "<p class=\"strip\">%s orders in this batch: %s enter themselves, "
        "%s need you, %s blocked. Entered so far: %s. Rejected: %s.</p>"
        "%s"
        "<section><h2>Run the bot</h2>"
        "<p>Run the bot first. The review list below opens after the bot "
        "has run. The bot waits between entries. That wait is the pace, "
        "and it is what keeps the system from being overloaded.</p>"
        "<form method=\"post\" action=\"/run\">"
        "<label for=\"delay\">Wait between entries (seconds)</label> "
        "<input type=\"number\" id=\"delay\" name=\"delay\" value=\"%s\" "
        "min=\"0\" max=\"10\" step=\"0.1\" style=\"width: 90px;\"> "
        "<button class=\"btn\" type=\"submit\">Run the bot</button></form>"
        "<p class=\"note\">%s</p>"
        "<form method=\"post\" action=\"/score\">"
        "<button class=\"btn ghost\" type=\"submit\">Score the batch again</button>"
        "</form></section>"
        "<section><h2>Needs you</h2>%s</section>"
        "<section><h2>All orders</h2>%s%s</section>"
        "<section><h2>Counts</h2>%s</section>"
        "<section><h2>Totals check</h2>%s</section>"
        "<section><h2>What did not go in as filed</h2>%s</section>"
        "<p><a href=\"/journal\">See the journal</a>: every step the bot "
        "and the people took, in order.</p>"
        "<p class=\"note\">All data on this page is dummy. Nothing here "
        "touches a real system.</p>"
        "</div></body></html>" % (
            CSS, counts["rows_in_file"], counts["scored_auto"],
            counts["scored_review"], counts["scored_escalate"],
            counts["executed"], counts["rejected_by_human"],
            flash, state.delay, run_line,
            render_review_queue(state), render_status_summary(state),
            render_batch_table(state),
            render_counts(state), render_totals(state),
            render_disagreements(state)))


def render_journal(state):
    path = os.path.join(state.out_dir, "journal.jsonl")
    try:
        with open(path, encoding="utf-8") as handle:
            lines = handle.read()
    except OSError:
        lines = "(journal is empty)"
    return (
        "<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        "<title>Journal: order entry</title><style>%s</style></head>"
        "<body><div class=\"sheet\"><h1>Journal</h1>"
        "<p>Every step the bot and the people took, in order.</p>"
        "<p><a href=\"/\">Back to the orders</a></p>"
        "<pre>%s</pre></div></body></html>" % (CSS, esc(lines)))


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass  # keep the terminal quiet

    def _send_html(self, body, status=200):
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _redirect(self, location):
        self.send_response(303)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/":
            self._send_html(render_dashboard(self.server.state))
        elif path == "/journal":
            self._send_html(render_journal(self.server.state))
        else:
            self._send_html("<h1>Not found.</h1><p><a href=\"/\">Back to the orders</a></p>",
                            status=404)

    def do_POST(self):
        state = self.server.state
        path = urlparse(self.path).path
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length).decode("utf-8", "replace")
        form = parse_qs(raw, keep_blank_values=True)

        def field(name, default=""):
            values = form.get(name)
            return values[0] if values else default

        if path == "/run":
            try:
                delay = float(field("delay", "1.0"))
            except ValueError:
                delay = 1.0
            info = state.run_bot(delay)
            if info["tried"] == 0:
                state.flash = ("Nothing left to run. The confident rows "
                               "are already entered.")
            else:
                state.flash = ("Bot run finished: %s entered out of %s tried, "
                               "in %s seconds (%s seconds between entries)."
                               % (info["entered"], info["tried"],
                                  info["seconds"], info["delay"]))
            self._redirect("/")
            return
        if path == "/score":
            state.reset()
            state.flash = "Batch scored again. 15 orders loaded."
            self._redirect("/")
            return
        if path == "/review":
            try:
                row_no = int(field("row_no", "0"))
            except ValueError:
                row_no = 0
            action = field("action", "")
            if action == "fix":
                submitted = {name: field(name, "") for name in FIX_FIELDS}
            else:
                submitted = {}
            ok, message = state.review_row(row_no, action, submitted)
            state.flash = message
            state.flash_err = not ok
            self._redirect("/")
            return
        self._send_html("<h1>Not found.</h1><p><a href=\"/\">Back to the orders</a></p>",
                        status=404)


def main():
    parser = argparse.ArgumentParser(
        description="Web control panel for the confidence-gated agent")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--delay", type=float, default=1.0,
                        help="seconds between bot actions (default 1.0)")
    parser.add_argument("--data", default=os.path.join(BASE_DIR, "data", "orders.csv"))
    parser.add_argument("--out", default=os.path.join(BASE_DIR, "output"))
    args = parser.parse_args()

    state = DashboardState(args.data, args.out, args.delay)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    server.state = state
    print("Control panel running at http://127.0.0.1:%d  (Ctrl+C to stop)"
          % args.port)
    print("Command-line version still works: python3 main.py --auto-review")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
