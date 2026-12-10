# Confidence-Gated Automation Agent

A small working prototype: a bot does repetitive office work, an agent
decides per row from a confidence score, and risky or low-confidence
rows go to a human. Built for daily business / office use.

All data is dummy. Fake names, fake amounts, fake codes. Nothing here
touches a real system, a real company, or the network.

## What it does

1. Loads a batch of orders from `data/orders.csv`.
2. Scores every row from 0 to 100 (`agent.py`).
3. The bot (`bot.py`) enters only the confident rows into a simulated
   web system (`portal.py`) — slowly, on purpose.
4. Unsure rows wait in a human review queue (`review.py`).
5. Writes a journal (`output/journal.jsonl`) and an audit report
   (`output/audit.json`) that cross-checks the totals.

## Confidence rules

Each row is checked against six explicit rules. The weights add up
to 100, and any single failed check drops the score below the
auto-execute threshold — so a row with a known problem is never
executed without a human looking at it first.

| Check | Weight | What it means |
| --- | --- | --- |
| Required fields present | 18 | order id, customer, code, qty, price, total, date |
| Product code valid | 18 | code exists in the catalog |
| Amounts numeric and in range | 18 | qty 1–1000, price 0–10000, total positive |
| Date parseable | 16 | a real YYYY-MM-DD calendar date |
| No duplicate key | 15 | order id not seen before in this batch |
| Line total matches | 15 | qty x unit price equals total |

Thresholds:

- **Score 90–100 → auto-execute.** The bot enters the row.
- **Score 60–89 → human review.** Approve, reject, or fix-and-approve.
- **Score below 60 → escalate / block.** Never sent to the bot.

Every score lists which checks passed and failed, and why.

## Pacing and resource controls (why the bot is slow on purpose)

Bots act in under a second. A fast bot can hammer a server: hundreds
of requests in seconds, retries piling up, and a target system that
slows down or locks the account. So this bot is built to be polite:

- **Delay between actions (default 1.0 s).** The bot never acts
  faster than the configured pace, no matter how fast it could go.
- **Max actions per minute (default 60).** A hard cap on any rolling
  60-second window, even if the delay is set low.
- **Batch size limit (default 50 rows).** One run can only do so much.
- **Retries only for temporary errors, with exponential backoff**
  (0.5 s, 1 s, 2 s). A permanent rejection (bad data) is never
  retried — retrying it only adds load and changes nothing.
- **The portal validates everything again.** Even an approved row is
  re-checked by the target system before it is accepted. That is the
  last line of defence.

## How to run the demo

```bash
cd confidence-agent
python3 main.py --auto-review
```

`--auto-review` is demo mode only: it applies scripted review
decisions (fix the obvious typos, reject the duplicate) so the whole
flow runs without prompts. It is clearly labelled as demo mode in the
output and the journal. A real run uses the interactive review:

```bash
python3 main.py
```

Options: `--delay 0.5` changes the pace, `--data` and `--out` change
the input file and output folder.

## Control panel (web dashboard)

The same agent, with a screen a person can work from. It runs on
your own computer only (localhost), with the Python standard library
— no extra packages, no network, no external files.

```bash
./run.sh
```

Then open http://127.0.0.1:8765 in a browser. Or run it directly:

```bash
python3 dashboard.py            # port 8765, delay 1.0 s
python3 dashboard.py --port 8000 --delay 0.5
```

On Windows, double-click `run.bat` instead.

What the panel shows, in plain language:

- **Run the bot** — set the wait between entries, then run. The bot
  enters only the confident rows, and the panel shows how long the
  run took and the pace it kept.
- **Needs you** — the unsure rows, each with the reason in plain
  words and three actions: Approve row, Reject row, or Fix and enter
  row (edit the fields, then enter). The list opens after the bot
  has run, because the bot goes first and the person second.
- **All orders** — every row with its confidence score, what the
  checks found, and what happened to it.
- **Counts, Totals check, What did not go in as filed** — the same
  audit as the command line: counts, totals reconciliation, and
  every disagreement with its reason.
- **Journal** — every step the bot and the people took, in order.

The panel reuses the same scoring, execution, review, and reporting
code as the command line (`agent.py`, `bot.py`, `portal.py`,
`review.py`, `report.py`). The command line still works exactly as
before: `python3 main.py` and `python3 main.py --auto-review`.

## How to ship

See [SHIP.md](SHIP.md) for the exact commands to create the GitHub
repo and push. Nothing has been pushed yet — that step waits for the
owner to say go. A release zip is built with:

```bash
zip -r confidence-agent-v1.zip . -x "output/*" "__pycache__/*" "*.pyc" "confidence-agent-v1.zip"
```

The zip leaves out `output/`, `__pycache__/`, and itself.

## What the demo shows

- 15 dummy rows: 7 auto-executed, 7 sent to human review,
  1 escalated.
- The review fixes 6 rows (missing name, wrong code, unreadable date,
  wrong total, qty 0, negative qty) and rejects 1 duplicate.
- One submission fails once with a temporary portal error and
  succeeds after a 0.5 s backoff retry.
- The audit reconciles the totals: executed 826.00 = source 773.50
  − rejected 62.50 − escalated 20.00 + human fixes 135.00.
- The run takes about 14 seconds for 13 portal submissions,
  which proves the 1.0 s pace is respected.

## Files

- `data/orders.csv` — dummy batch of 15 orders, with planted problems
- `agent.py` — confidence scoring
- `portal.py` — simulated target system (no network)
- `bot.py` — executor with pacing, rate cap, retries, backoff
- `review.py` — human review queue (interactive + demo mode)
- `report.py` — journal and audit report
- `main.py` — runs the whole flow end to end (command line)
- `dashboard.py` — web control panel (standard library only, localhost)
- `run.sh` / `run.bat` — start the control panel
- `LICENSE` — MIT, copyright Muhammad Rifki
- `SHIP.md` — exact commands to create the GitHub repo and push
- `.gitignore` — keeps `output/`, `__pycache__/`, and zips out of git
