# CronLens

**Understand your cron schedules before deploying them.**

CronLens is a lightweight, dependency-free Python 3.10+ CLI for traditional numeric five-field cron expressions. It validates syntax, explains expanded fields, and previews scheduled matching timestamps in UTC. It never executes a command, reads a crontab, changes a schedule, or contacts a server.

## Install

Once the repository is published:

```bash
python -m pip install git+https://github.com/borayeim-blip/cronlens.git
cronlens --version
```

From a local checkout, use `python -m pip install .`. You can also invoke `python -m cronlens`.

## Examples

Quote the expression so the shell does not expand wildcards.

```bash
cronlens validate "*/15 9-17 * * 1-5"
cronlens explain "0 9 1,15 * 1"
cronlens next "*/15 * * * *" --start 2027-01-01T00:00:00Z --count 3
cronlens next "0 0 29 2 *" --start 2027-01-01T00:00:00Z --count 1 --json
```

The third command returns 00:15, 00:30, and 00:45 UTC on January 1, 2027. The fourth returns February 29, 2028 at midnight UTC.

## Supported grammar

| Field | Numeric range |
| --- | --- |
| Minute | 0–59 |
| Hour | 0–23 |
| Day of month | 1–31 |
| Month | 1–12 |
| Day of week | 0–7 (0 and 7 are Sunday) |

Each field accepts numbers, comma-separated lists, ascending inclusive ranges, wildcards, and steps on wildcards or ranges (e.g. `*/10`, `1-5/2`). Descending/wrapping ranges, aliases (MON, JAN), macros (@daily), seconds/year fields, Quartz-specific syntax and shell commands are not supported. Step sizes cannot exceed the field width.

**Day semantics:** Traditional Vixie cron uses OR when both day-of-month and day-of-week are restricted. If either starts with a wildcard, including `*/n`, both day fields must match. For instance, `0 9 1 * 1` matches both the first of each month and every Monday at 09:00 UTC; a day matching both is listed once. Month, hour and minute must always match.

Validation is syntactic; a valid expression such as `0 0 31 2 *` may have no calendar matches.

## Preview rules and limits

- UTC only; no local time zones, daylight saving, leap seconds, scheduler delays, or actual job execution.
- `--start` accepts explicit ISO 8601 UTC timestamps ending in `Z` or `+00:00`; default is current UTC.
- Matches occur at minute boundaries strictly after the starting timestamp.
- The expression is limited to 1,024 characters, result count to 1–100 (default 5), and the search to 2,928 calendar dates (or Python's date limit). Sparse schedules may return partial or zero results; this does not prove the schedule can never run.
- `--json` produces structured reports; invalid syntax produces a JSON error for parsed command requests. Argument-parser errors use standard CLI diagnostics.

| Exit code | Meaning |
| --- | --- |
| 0 | Valid/explained expression or all requested matches found |
| 1 | Preview bounded before all requested matches were found |
| 2 | Invalid expression, timestamp or CLI arguments |

## Development

```bash
python -m pip install .
python -m unittest discover -s tests -v
```

The CI matrix is configured for Ubuntu, Windows and macOS with Python 3.10 and 3.13.

MIT — YEIM BORA.
