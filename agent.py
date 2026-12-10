"""Confidence scoring for order rows.

Every row in the dummy batch is checked against six explicit rules.
Each rule has a weight. A perfect row scores 100.
No randomness, no network, no real data.
"""

from datetime import datetime
from decimal import Decimal, InvalidOperation

CATALOG = {"SKU-1001", "SKU-1002", "SKU-1003", "SKU-1004", "SKU-1005"}

REQUIRED_FIELDS = ["order_id", "customer", "product_code", "qty",
                   "unit_price", "total", "date"]

# Weights add up to 100. Any single failed check drops the score below
# the auto-execute threshold (90), so no row with a known problem is
# ever executed without a human looking at it first.
WEIGHTS = {
    "required_fields": 18,
    "valid_code": 18,
    "amounts_valid": 18,
    "date_valid": 16,
    "not_duplicate": 15,
    "totals_match": 15,
}

AUTO_THRESHOLD = 90    # >= 90: the bot may execute the row on its own
REVIEW_THRESHOLD = 60  # 60-89: human review queue; below 60: escalate / block


def parse_decimal(text):
    """Return a Decimal, or None if the text is not a number."""
    try:
        return Decimal(str(text).strip())
    except (InvalidOperation, ValueError, AttributeError):
        return None


def parse_date(text):
    """Return a date for a real YYYY-MM-DD value, else None."""
    try:
        return datetime.strptime(str(text).strip(), "%Y-%m-%d").date()
    except (ValueError, AttributeError):
        return None


def check_required_fields(row):
    missing = [f for f in REQUIRED_FIELDS if not str(row.get(f, "")).strip()]
    if missing:
        return False, "missing: " + ", ".join(missing)
    return True, "all required fields present"


def check_valid_code(row):
    code = str(row.get("product_code", "")).strip()
    if code in CATALOG:
        return True, "code %s is in the catalog" % code
    return False, "code %s is not in the catalog" % code


def check_amounts_valid(row):
    problems = []
    qty_raw = str(row.get("qty", "")).strip()
    try:
        qty = int(qty_raw)
    except ValueError:
        qty = None
        problems.append("qty %r is not a whole number" % qty_raw)
    if qty is not None and not (1 <= qty <= 1000):
        problems.append("qty %s is outside 1-1000" % qty)
    price = parse_decimal(row.get("unit_price", ""))
    if price is None:
        problems.append("unit_price %r is not a number" % row.get("unit_price", ""))
    elif not (Decimal("0") < price <= Decimal("10000")):
        problems.append("unit_price %s is outside 0-10000" % price)
    total = parse_decimal(row.get("total", ""))
    if total is None:
        problems.append("total %r is not a number" % row.get("total", ""))
    elif total <= 0:
        problems.append("total %s is not positive" % total)
    if problems:
        return False, "; ".join(problems)
    return True, "qty, unit_price and total are numeric and in range"


def check_date_valid(row):
    date = parse_date(row.get("date", ""))
    if date is None:
        return False, "date %r is not a real YYYY-MM-DD date" % row.get("date", "")
    return True, "date %s is a real calendar date" % date


def check_totals_match(row):
    qty = parse_decimal(row.get("qty", ""))
    price = parse_decimal(row.get("unit_price", ""))
    total = parse_decimal(row.get("total", ""))
    if qty is None or price is None or total is None:
        return False, "cannot verify total: non-numeric amount"
    expected = qty * price
    if expected == total:
        return True, "qty x unit_price = total (%s)" % total
    return False, "total is %s but qty x unit_price = %s" % (total, expected)


CHECKS = [
    ("required_fields", check_required_fields),
    ("valid_code", check_valid_code),
    ("amounts_valid", check_amounts_valid),
    ("date_valid", check_date_valid),
    ("not_duplicate", None),  # needs batch context, handled in score_row
    ("totals_match", check_totals_match),
]


def score_row(row, is_duplicate):
    """Score one row. Returns score, per-check results, and a decision."""
    checks = []
    score = 0
    for name, func in CHECKS:
        if name == "not_duplicate":
            if is_duplicate:
                passed = False
                detail = "order_id %s already appeared in this batch" % row.get("order_id", "")
            else:
                passed = True
                detail = "order_id seen for the first time"
        else:
            passed, detail = func(row)
        weight = WEIGHTS[name]
        if passed:
            score += weight
        checks.append({"check": name, "weight": weight,
                       "passed": passed, "detail": detail})
    if score >= AUTO_THRESHOLD:
        decision = "auto"
    elif score >= REVIEW_THRESHOLD:
        decision = "review"
    else:
        decision = "escalate"
    return {"row": dict(row), "score": score, "checks": checks,
            "decision": decision}


def score_batch(rows):
    """Score a list of row dicts. Adds a 1-based row_no to each result."""
    seen = set()
    scored = []
    for index, row in enumerate(rows, start=1):
        order_id = str(row.get("order_id", "")).strip()
        is_duplicate = bool(order_id) and order_id in seen
        if order_id:
            seen.add(order_id)
        result = score_row(row, is_duplicate)
        result["row_no"] = index
        scored.append(result)
    return scored
