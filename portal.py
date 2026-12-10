"""Simulated target system (the 'portal' the bot types into).

This module pretends to be the web system the bot enters orders into.
It keeps accepted entries in memory, validates every submission the
way a real form would, and never touches the network.

submit() returns one of:
- "accepted": the entry was recorded.
- "rejected": a permanent problem (bad data). Retrying will not help.
- "transient_error": a temporary problem. Retrying may help.
"""

from decimal import Decimal

from agent import CATALOG, parse_date, parse_decimal

REQUIRED_FIELDS = ["customer", "product_code", "qty",
                   "unit_price", "total", "date"]


class SimulatedPortal:
    def __init__(self, transient_fail_once=None):
        self.accepted = {}  # order_id -> entry
        self.submissions = 0
        self._transient_fail_once = set(transient_fail_once or [])
        self._transient_failed = set()

    def submit(self, entry):
        self.submissions += 1
        order_id = str(entry.get("order_id", "")).strip()
        # Demo hook: fail once with a temporary error, then succeed.
        # This exercises the bot's retry + backoff behaviour in a
        # deterministic way (no randomness).
        if order_id in self._transient_fail_once and order_id not in self._transient_failed:
            self._transient_failed.add(order_id)
            return {"status": "transient_error", "reason": "portal busy, try again"}
        # Permanent validation: same rules as the agent, plus the
        # duplicate guard (an order already entered is rejected).
        if not order_id:
            return {"status": "rejected", "reason": "order_id is required"}
        if order_id in self.accepted:
            return {"status": "rejected", "reason": "order_id %s already entered" % order_id}
        for field in REQUIRED_FIELDS:
            if not str(entry.get(field, "")).strip():
                return {"status": "rejected", "reason": "field %s is empty" % field}
        if str(entry.get("product_code", "")).strip() not in CATALOG:
            return {"status": "rejected", "reason": "unknown product code"}
        if parse_date(entry.get("date", "")) is None:
            return {"status": "rejected", "reason": "date is not a real YYYY-MM-DD date"}
        qty = parse_decimal(entry.get("qty", ""))
        price = parse_decimal(entry.get("unit_price", ""))
        total = parse_decimal(entry.get("total", ""))
        if qty is None or price is None or total is None:
            return {"status": "rejected", "reason": "amounts are not numeric"}
        if not (1 <= qty <= 1000):
            return {"status": "rejected", "reason": "qty outside 1-1000"}
        if not (Decimal("0") < price <= Decimal("10000")):
            return {"status": "rejected", "reason": "unit_price outside 0-10000"}
        if total <= 0:
            return {"status": "rejected", "reason": "total is not positive"}
        if qty * price != total:
            return {"status": "rejected", "reason": "total does not match qty x unit_price"}
        self.accepted[order_id] = dict(entry)
        return {"status": "accepted", "reason": "entered into the portal"}
