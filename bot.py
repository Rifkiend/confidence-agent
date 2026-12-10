"""Executor bot: submits approved rows to the simulated portal.

Speed and load controls (the whole point of this file):
- delay: minimum seconds between two actions (default 1.0).
  The bot NEVER acts faster than this. A bot that fires one action
  per second (or faster) can hammer a real server; the delay keeps
  the load polite and predictable.
- max_per_minute: hard cap on actions in any rolling 60 seconds.
- batch_size: maximum rows handled in one run.
- max_retries + exponential backoff: only temporary portal errors
  are retried. Permanent rejections are never retried, because
  retrying bad data only adds load and changes nothing.
"""

import time


class Bot:
    def __init__(self, portal, delay=1.0, max_per_minute=60, batch_size=50,
                 max_retries=3, backoff_base=0.5, log=None):
        self.portal = portal
        self.delay = float(delay)
        self.max_per_minute = int(max_per_minute)
        self.batch_size = int(batch_size)
        self.max_retries = int(max_retries)
        self.backoff_base = float(backoff_base)
        self.log = log or (lambda *args, **kwargs: None)
        self._action_times = []  # timestamps of recent submissions

    def _wait_for_pace(self):
        """Block until the next action is allowed. Never act faster."""
        # 1. Fixed delay between actions.
        if self.delay > 0:
            time.sleep(self.delay)
        # 2. Rolling rate cap: at most max_per_minute actions per 60 s.
        now = time.time()
        self._action_times = [t for t in self._action_times if now - t < 60]
        if len(self._action_times) >= self.max_per_minute:
            wait = 60 - (now - self._action_times[0]) + 0.05
            self.log("rate_limit", None, seconds=round(wait, 2))
            time.sleep(wait)
            now = time.time()
            self._action_times = [t for t in self._action_times if now - t < 60]
        self._action_times.append(time.time())

    def _submit_with_retry(self, entry):
        order_id = entry.get("order_id", "")
        attempts = 0
        while True:
            attempts += 1
            self._wait_for_pace()
            result = self.portal.submit(entry)
            status = result["status"]
            if status == "accepted":
                return {"order_id": order_id, "status": "accepted",
                        "attempts": attempts, "reason": result["reason"]}
            if status == "transient_error" and attempts <= self.max_retries:
                wait = self.backoff_base * (2 ** (attempts - 1))
                self.log("retry", order_id, attempt=attempts, wait=wait,
                         reason=result["reason"])
                time.sleep(wait)
                continue
            return {"order_id": order_id, "status": "failed",
                    "attempts": attempts, "reason": result["reason"]}

    def execute(self, entries):
        """Submit up to batch_size entries, in order. Returns results."""
        results = []
        for entry in list(entries)[: self.batch_size]:
            results.append(self._submit_with_retry(entry))
        return results
