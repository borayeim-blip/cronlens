from contextlib import redirect_stdout, redirect_stderr
from datetime import datetime, timezone
import io
import json
import unittest
from unittest.mock import patch

from cronlens.cli import CronError, MAX_DAYS, main, next_matches, parse, parse_start, iso


class ParseTests(unittest.TestCase):
    def test_expanded_values(self):
        s = parse("*/15 9-17/2 1,15 1-3 0,7")
        self.assertEqual(s.fields[0].values, {0, 15, 30, 45})
        self.assertEqual(s.fields[1].values, {9, 11, 13, 15, 17})
        self.assertEqual(s.fields[2].values, {1, 15})
        self.assertEqual(s.fields[3].values, {1, 2, 3})
        self.assertEqual(s.fields[4].values, {0})

    def test_invalid(self):
        for expr in ("* * * *", "* * * * * *", "60 * * * *", "* 24 * * *",
                     "* * 0 * *", "* * * 13 *", "* * * * 8", "5-1 * * * *",
                     "*/0 * * * *", "*/61 * * * *", "1/2 * * * *",
                     "*, * * * *", "* * * * MON", "@daily", "*/1/2 * * * *", "a"*1025):
            with self.subTest(expr=expr), self.assertRaises(CronError):
                parse(expr)

    def test_day_rules(self):
        self.assertEqual(parse("0 0 1 * 1").day_rule, "OR")
        self.assertEqual(parse("0 0 * * 1").day_rule, "AND")
        self.assertEqual(parse("0 0 */2 * 1").day_rule, "AND")

    def test_utc_start(self):
        self.assertEqual(parse_start("2027-01-01T12:34Z").tzinfo, timezone.utc)
        self.assertEqual(iso(parse_start("2027-01-01T12:34:56+00:00")), "2027-01-01T12:34:56Z")
        for bad in ("2027-01-01", "2027-01-01T00:00", "2027-01-01T00:00+07:00", "2027-02-29T00:00Z", "2027-01-01T00:00:60Z"):
            with self.subTest(bad=bad), self.assertRaises(CronError):
                parse_start(bad)


    def test_fractional_start_all_lengths(self):
        for fraction in ("1", "12", "123", "1234", "12345", "123456", "000001"):
            for suffix in ("Z", "+00:00"):
                with self.subTest(fraction=fraction, suffix=suffix):
                    timestamp = parse_start(f"2027-01-01T12:34:56.{fraction}{suffix}")
                    self.assertEqual(timestamp.microsecond, int(fraction.ljust(6, "0")))
                    self.assertEqual(timestamp.tzinfo, timezone.utc)

    def test_fraction_normalized_for_python310(self):
        # Assert the exact input passed to the Python 3.10-compatible parser.
        with patch("cronlens.cli.datetime") as parser:
            parser.fromisoformat.return_value = datetime(2027, 12, 31, 23, 59, 59, 990000, timezone.utc)
            self.assertEqual(parse_start("2027-12-31T23:59:59.99Z").microsecond, 990000)
            parser.fromisoformat.assert_called_once_with("2027-12-31T23:59:59.990000+00:00")

    def test_invalid_fractional_start(self):
        for bad in ("2027-01-01T12:34:56.Z", "2027-01-01T12:34:56.1234567Z",
                    "2027-01-01T12:34.12Z", "2027-01-01T12:34:56.١Z",
                    "2027-01-01T12:34:56,1Z", "2027-01-01T12:34:56.1+01:00",
                    "2027-01-01T12:34:60.1Z", "2027-01-01T24:00:00.1Z"):
            with self.subTest(bad=bad), self.assertRaises(CronError):
                parse_start(bad)


class NextTests(unittest.TestCase):
    def expected(self, expr, start, count, expected):
        result, complete = next_matches(parse(expr), parse_start(start), count)
        self.assertTrue(complete)
        self.assertEqual([iso(x) for x in result], expected)

    def test_exclusive_boundary(self):
        self.expected("*/15 * * * *", "2027-01-01T00:00:00Z", 3,
                      ["2027-01-01T00:15:00Z", "2027-01-01T00:30:00Z", "2027-01-01T00:45:00Z"])

    def test_seconds_and_year_boundary(self):
        self.expected("* * * * *", "2027-12-31T23:59:59.99Z", 2,
                      ["2028-01-01T00:00:00Z", "2028-01-01T00:01:00Z"])

    def test_leap_year(self):
        self.expected("0 0 29 2 *", "2027-01-01T00:00Z", 1, ["2028-02-29T00:00:00Z"])
        self.expected("0 0 29 2 *", "2096-03-01T00:00Z", 1, ["2104-02-29T00:00:00Z"])

    def test_dom_dow_or_and_dedup(self):
        self.expected("0 9 1 * 1", "2027-01-01T00:00Z", 6,
                      ["2027-01-01T09:00:00Z", "2027-01-04T09:00:00Z",
                       "2027-01-11T09:00:00Z", "2027-01-18T09:00:00Z",
                       "2027-01-25T09:00:00Z", "2027-02-01T09:00:00Z"])

    def test_wildcard_step_and(self):
        self.expected("0 9 */2 * 1", "2027-01-01T00:00Z", 2,
                      ["2027-01-11T09:00:00Z", "2027-01-25T09:00:00Z"])

    def test_month_always_required(self):
        self.expected("0 0 1 2 1", "2027-01-01T00:00Z", 1, ["2027-02-01T00:00:00Z"])

    def test_sunday_7(self):
        self.expected("0 0 * * 7", "2027-01-01T00:00Z", 1, ["2027-01-03T00:00:00Z"])

    def test_impossible_bounded(self):
        result, complete = next_matches(parse("0 0 31 2 *"), parse_start("2027-01-01T00:00Z"), 1)
        self.assertEqual(result, [])
        self.assertFalse(complete)

    def test_max_datetime(self):
        self.assertEqual(next_matches(parse("* * * * *"), parse_start("9999-12-31T23:59Z"), 1), ([], False))

    def test_invalid_requested_count(self):
        for count in (0, 101):
            with self.assertRaises(CronError):
                next_matches(parse("* * * * *"), parse_start("2027-01-01T00:00Z"), count)
        with self.assertRaises(CronError):
            next_matches(parse("* * * * *"), datetime(2027, 1, 1), 1)


class CliTests(unittest.TestCase):
    def run_json(self, args, expected):
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(main(args + ["--json"]), expected)
        return json.loads(out.getvalue())

    def test_validate_json(self):
        self.assertTrue(self.run_json(["validate", "* * * * *"], 0)["valid"])
        self.assertFalse(self.run_json(["validate", "invalid"], 2)["valid"])

    def test_explain_json(self):
        report = self.run_json(["explain", "0 9 1 * 1"], 0)
        self.assertEqual(report["day_rule"], "OR")

    def test_next_json_and_bound(self):
        report = self.run_json(["next", "0 0 31 2 *", "--start", "2027-01-01T00:00Z"], 1)
        self.assertFalse(report["complete"])
        self.assertEqual(report["max_calendar_days"], MAX_DAYS)

    def test_plain_error(self):
        with redirect_stderr(io.StringIO()) as out:
            self.assertEqual(main(["validate", "invalid"]), 2)
        self.assertIn("Invalid input", out.getvalue())


if __name__ == "__main__":
    unittest.main()
