"""Validate/explain five-field cron; preview timestamps without executing jobs."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
import json
import re

UTC = timezone.utc
MAX_EXPRESSION = 1024
MAX_COUNT = 100
MAX_DAYS = 366 * 8
SPECS = (("minute", 0, 59), ("hour", 0, 23), ("day_of_month", 1, 31),
         ("month", 1, 12), ("day_of_week", 0, 7))


class CronError(ValueError):
    """Invalid expression or preview request."""


@dataclass(frozen=True)
class Field:
    name: str
    raw: str
    values: frozenset[int]

    @property
    def starts_wildcard(self) -> bool:
        # Vixie cron distinguishes syntactic wildcard-first day fields.
        return self.raw.startswith("*")


@dataclass(frozen=True)
class Schedule:
    expression: str
    fields: tuple[Field, ...]

    @property
    def day_rule(self) -> str:
        return "AND" if self.fields[2].starts_wildcard or self.fields[4].starts_wildcard else "OR"

    def date_matches(self, day: date) -> bool:
        dom, month, dow = self.fields[2:]
        if day.month not in month.values:
            return False
        dom_ok = day.day in dom.values
        dow_ok = (day.weekday() + 1) % 7 in dow.values
        return (dom_ok and dow_ok) if self.day_rule == "AND" else (dom_ok or dow_ok)

    def describe(self) -> dict:
        return {
            "expression": self.expression,
            "timezone": "UTC",
            "fields": {f.name: {"input": f.raw, "values": sorted(f.values)} for f in self.fields},
            "day_rule": self.day_rule,
            "day_rule_detail": (
                "Both day fields must match (at least one begins with *)."
                if self.day_rule == "AND" else
                "Either day-of-month or day-of-week suffices (both restricted)."
            ),
            "day_of_week": "0=Sunday (also 7 in input), 1=Monday, ..., 6=Saturday",
        }


def _number(text: str, field: str) -> int:
    if not re.fullmatch(r"[0-9]{1,4}", text):
        raise CronError(f"{field}: expected a numeric value")
    return int(text)


def parse(expression: str) -> Schedule:
    if len(expression) > MAX_EXPRESSION:
        raise CronError(f"expression exceeds {MAX_EXPRESSION} characters")
    parts = expression.split()
    if len(parts) != 5:
        raise CronError("expected exactly five fields: minute hour day-of-month month day-of-week")
    fields = []
    for raw, (name, minimum, maximum) in zip(parts, SPECS):
        values: set[int] = set()
        for item in raw.split(","):
            base, sep, step_text = item.partition("/")
            step = _number(step_text, name) if sep else 1
            if not 1 <= step <= maximum - minimum + 1:
                raise CronError(f"{name}: step out of range (1–{maximum-minimum+1})")
            if base == "*":
                start, end = minimum, maximum
            elif "-" in base:
                left, right = base.split("-", 1)
                start, end = _number(left, name), _number(right, name)
            else:
                if sep:
                    raise CronError(f"{name}: steps require a wildcard or range")
                start = end = _number(base, name)
            if not minimum <= start <= end <= maximum:
                raise CronError(f"{name}: values must be between {minimum} and {maximum}, in ascending order")
            values.update(range(start, end + 1, step))
        if name == "day_of_week" and 7 in values:
            values.discard(7)
            values.add(0)
        fields.append(Field(name, raw, frozenset(values)))
    return Schedule(" ".join(parts), tuple(fields))


def parse_start(text: str) -> datetime:
    # Explicit UTC only: date and minute required; seconds/fractions optional.
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]{1,6})?)?(?:Z|\+00:00)", text):
        raise CronError("start must be ISO 8601 UTC, e.g. 2027-01-01T00:00:00Z")
    # Python 3.10 accepts only 3 or 6 fractional digits in fromisoformat.
    # The validated grammar allows 1–6; right-pad to exact microseconds.
    normalized = re.sub(r"\.([0-9]{1,6})", lambda m: "." + m.group(1).ljust(6, "0"), text)
    try:
        return datetime.fromisoformat(normalized.replace("Z", "+00:00"))
    except ValueError as exc:
        raise CronError("invalid UTC date or time") from exc


def next_matches(schedule: Schedule, start: datetime, count: int) -> tuple[list[datetime], bool]:
    """Strictly after start, bounded by at most MAX_DAYS calendar dates examined."""
    if start.utcoffset() != timedelta(0):
        raise CronError("start must be timezone-aware UTC")
    if not 1 <= count <= MAX_COUNT:
        raise CronError(f"count must be between 1 and {MAX_COUNT}")
    start = start.astimezone(UTC)
    result: list[datetime] = []
    minutes = sorted(schedule.fields[0].values)
    hours = sorted(schedule.fields[1].values)
    day = start.date()
    for _ in range(MAX_DAYS):
        if schedule.date_matches(day):
            for hour in hours:
                for minute in minutes:
                    candidate = datetime.combine(day, time(hour, minute), UTC)
                    if candidate > start:
                        result.append(candidate)
                        if len(result) == count:
                            return result, True
        if day == date.max:
            break
        day += timedelta(days=1)
    return result, False


def iso(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


def main(argv: list[str] | None = None) -> int:
    from . import __version__
    parser = argparse.ArgumentParser(prog="cronlens", description="Read-only numeric UTC cron schedule analysis")
    parser.add_argument("--version", action="version", version=f"cronlens {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("validate", "explain", "next"):
        p = sub.add_parser(name)
        p.add_argument("expression", help="Quoted five-field numeric cron expression")
        p.add_argument("--json", action="store_true")
        if name == "next":
            p.add_argument("--start", help="Exclusive UTC ISO 8601 start; default now (UTC)")
            p.add_argument("--count", type=int, default=5)
    args = parser.parse_args(argv)
    try:
        schedule = parse(args.expression)
        if args.command == "validate":
            report = {"valid": True, "expression": schedule.expression, "timezone": "UTC"}
            lines = [f"Valid cron expression: {schedule.expression} (UTC)"]
        elif args.command == "explain":
            report = schedule.describe()
            lines = [f"{schedule.expression} (UTC)"]
            lines.extend(f"{name}: {value['input']} → {', '.join(map(str, value['values']))}"
                         for name, value in report["fields"].items())
            lines.extend([report["day_rule_detail"], report["day_of_week"]])
        else:
            start = parse_start(args.start) if args.start is not None else datetime.now(UTC)
            matches, complete = next_matches(schedule, start, args.count)
            report = {"expression": schedule.expression, "timezone": "UTC",
                      "start_exclusive": iso(start), "requested": args.count,
                      "matches": [iso(m) for m in matches], "complete": complete,
                      "max_calendar_days": MAX_DAYS}
            lines = [f"Next occurrences strictly after {iso(start)} (UTC)", *report["matches"]]
            if not complete:
                lines.append(f"Only {len(matches)} of {args.count} matches within the {MAX_DAYS}-date search bound or datetime limit.")
            print(json.dumps(report, indent=2) if args.json else "\n".join(lines))
            return 0 if complete else 1
    except CronError as exc:
        import sys
        if args.json:
            print(json.dumps({"valid": False, "error": str(exc)}))
        else:
            print(f"Invalid input: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2) if args.json else "\n".join(lines))
    return 0
