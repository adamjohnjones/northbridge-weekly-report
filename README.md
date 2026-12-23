# Automated weekly sales and margin report

[![tests](https://github.com/adamjohnjones/northbridge-weekly-report/actions/workflows/tests.yml/badge.svg)](https://github.com/adamjohnjones/northbridge-weekly-report/actions/workflows/tests.yml)

Turns a sales export into one checked page every week. Built for **Northbridge Health Supply, a fictional distributor. All data is synthetic.**

![Weekly report](docs/report.png)

## The problem
Weekly reporting is often copied together by hand. It takes time, and nobody can tell whether the totals are complete.

## How it works
```
CSV exports -> validation -> last complete week -> totals and comparisons -> reconciliation -> HTML + CSV + summary.json
```
It compares the week with the one before and with the same ISO week a year earlier, shows 13 weeks of revenue, breaks results down by branch and category, and lists lines sold below cost.

## Run it
Python 3.10 or later, no other packages.
```
python src/weekly_report.py
python src/weekly_report.py --week 2026-10-05 --force
python -m unittest discover -s tests
```
Each week gets its own folder in `output/`. Running again does nothing, so it is safe to schedule daily with cron or Windows Task Scheduler.

The data is already in `data/`. `python generate_demo_data.py`, run inside that folder, recreates it from a fixed seed.

## Errors and data quality
- Missing files or columns, or an empty week, stop the run with exit code 2.
- Rows with unknown ids, bad values or a line total that is not quantity x price are rejected; above 1% the run stops.
- Branch and category totals must reconcile with the headline, or no report is written.
- Exact repeated lines are counted and flagged, not silently removed.

## What it saves
If someone spent an hour a week building this by hand, that would be about 50 hours a year. This is an **illustrative assumption**, not a measurement.

## Limitations
- A week counts as complete once data reaches its Friday; public holidays are not considered.
- One currency, no returns or credit notes, and cost is taken as recorded on each line.
- It writes files only. Delivery by email or chat is left out on purpose.
