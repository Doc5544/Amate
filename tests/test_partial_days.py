"""Partial-day handling: a flaky source must not lose whole days."""
import tempfile, unittest
from datetime import date, timedelta
from decimal import Decimal as D
from unittest import mock

from amate.data import cli, dukascopy, http
from amate.data.bars import Bar, DataError, day_bounds
from amate.data.instruments import INSTRUMENTS
from amate.data.store import day_path, missing_path, read_day, read_missing, write_day

EUR = INSTRUMENTS["EURUSD"]
DAY = date(2025, 3, 10)           # a Monday
START, _ = day_bounds(DAY)


def bi5(records):
    import lzma, struct
    raw = b"".join(struct.pack(">IIIff", ms, ask, bid, 1.0, 1.0) for ms, ask, bid in records)
    return lzma.compress(raw, format=lzma.FORMAT_ALONE)


def qbar(ts):
    return Bar(ts=ts, o=D("1.1"), h=D("1.1"), l=D("1.1"), c=D("1.1"), ao=D("1.1001"), ah=D("1.1001"),
               al=D("1.1001"), ac=D("1.1001"), ticks=2, kind="quote")


def hour_of(url):
    return int(url.rsplit("/", 1)[1][:2])


class FetchHours(unittest.TestCase):
    def good_hour(self):
        return bi5([(0, 110005, 110000), (1000, 110006, 110001)])

    def test_isolated_failures_do_not_lose_the_day(self):
        def getter(url):
            h = hour_of(url)
            if h in (5, 17): raise http.FetchError("HTTP Error 503")
            return self.good_hour()
        r = dukascopy.fetch_hours(EUR, DAY, getter=getter, delay=0)
        self.assertEqual(r.missing, [5, 17]); self.assertFalse(r.stopped)
        self.assertEqual(len(r.bars), 22)                                 # 22 good hours kept

    def test_404_is_no_data_not_missing(self):
        r = dukascopy.fetch_hours(EUR, DAY, getter=lambda u: None, delay=0)
        self.assertEqual((r.bars, r.missing, r.stopped), ([], [], False))

    def test_stops_after_consecutive_failures_and_marks_rest_missing(self):
        calls = []
        def getter(url): calls.append(url); raise http.FetchError("503")
        r = dukascopy.fetch_hours(EUR, DAY, getter=getter, delay=0)
        self.assertEqual(len(calls), 4); self.assertTrue(r.stopped); self.assertEqual(r.missing, list(range(24)))

    def test_success_resets_the_consecutive_counter(self):
        def getter(url):
            if hour_of(url) in (1, 2, 3, 5, 6, 7): raise http.FetchError("503")      # runs of 3, never 4
            return self.good_hour()
        r = dukascopy.fetch_hours(EUR, DAY, getter=getter, delay=0)
        self.assertFalse(r.stopped); self.assertEqual(r.missing, [1, 2, 3, 5, 6, 7])

    def test_corrupt_hour_is_missing_not_a_crash(self):
        def getter(url): return b"corrupt" if hour_of(url) == 9 else self.good_hour()
        r = dukascopy.fetch_hours(EUR, DAY, getter=getter, delay=0)
        self.assertEqual(r.missing, [9])

    def test_wrong_divisor_still_raises(self):
        bad = type(EUR)(**{**EUR.__dict__, "divisor": 1})
        with self.assertRaises(DataError): dukascopy.fetch_hours(bad, DAY, getter=lambda u: self.good_hour(), delay=0)

    def test_only_requested_hours_are_fetched(self):
        seen = []
        def getter(url): seen.append(hour_of(url)); return self.good_hour()
        dukascopy.fetch_hours(EUR, DAY, hours=[4, 9], getter=getter, delay=0)
        self.assertEqual(seen, [4, 9])


class Sidecar(unittest.TestCase):
    def test_roundtrip_and_removal(self):
        with tempfile.TemporaryDirectory() as root:
            write_day(root, "EURUSD", DAY, [qbar(START)], missing_hours=[17, 5, 5])
            self.assertEqual(read_missing(root, "EURUSD", DAY), [5, 17])
            write_day(root, "EURUSD", DAY, [qbar(START)], missing_hours=[])
            self.assertFalse(missing_path(root, "EURUSD", DAY).exists())
            self.assertEqual(read_missing(root, "EURUSD", DAY), [])

    def test_corrupt_sidecar_means_whole_day_missing(self):
        with tempfile.TemporaryDirectory() as root:
            write_day(root, "EURUSD", DAY, [qbar(START)], missing_hours=[1])
            missing_path(root, "EURUSD", DAY).write_text("garbage")
            self.assertEqual(read_missing(root, "EURUSD", DAY), list(range(24)))


class RangeBehaviour(unittest.TestCase):
    def test_partial_day_is_saved_then_healed_fetching_only_missing_hours(self):
        day = date(2025, 3, 11)
        s = day_bounds(day)[0]
        calls = []
        def fake(inst, d, hours, **k):
            calls.append(list(hours))
            if len(calls) == 1:
                return dukascopy.HourFetch([qbar(s), qbar(s + 60)], [5], False, "HTTPError 503")
            return dukascopy.HourFetch([qbar(s + 5 * 3600)], [], False)
        with tempfile.TemporaryDirectory() as root, mock.patch.object(dukascopy, "fetch_hours", side_effect=fake):
            r1 = cli.fetch_range(root, "EURUSD", day, day, cooldown=0)
            self.assertEqual((r1.ok, r1.incomplete), (0, 1)); self.assertEqual(read_missing(root, "EURUSD", day), [5])
            r2 = cli.fetch_range(root, "EURUSD", day, day, cooldown=0)
            self.assertEqual((r2.ok, r2.incomplete), (1, 0))
            self.assertEqual(calls, [list(range(24)), [5]])                 # second run fetched ONLY hour 5
            self.assertEqual(len(read_day(root, "EURUSD", day)), 3)         # old + new bars merged
            self.assertEqual(read_missing(root, "EURUSD", day), [])
            r3 = cli.fetch_range(root, "EURUSD", day, day, cooldown=0)      # complete day is skipped entirely
            self.assertEqual(len(calls), 2); self.assertEqual((r3.ok, r3.incomplete, r3.failed), (0, 0, 0))

    def test_abort_after_consecutive_throttled_days_records_unattempted_days_and_cools_down(self):
        sleeps = []
        def stopped(inst, d, hours, **k): return dukascopy.HourFetch([], list(range(24)), True, "503")
        with tempfile.TemporaryDirectory() as root, mock.patch.object(dukascopy, "fetch_hours", side_effect=stopped) as m:
            r = cli.fetch_range(root, "EURUSD", date(2025, 3, 3), date(2025, 3, 14), cooldown=60, sleep=sleeps.append)
        self.assertEqual(m.call_count, 3)                                   # ABORT after 3 bad days
        self.assertEqual(sleeps, [60, 60])                                  # cooled down between bad days, not after abort
        self.assertEqual(len(set(r.problem_days)), 11)                      # 12 days minus the Saturday = 11: 3 attempted + 8 unattempted
        self.assertEqual(r.problem_days[0], date(2025, 3, 14))             # newest first

    def test_isolated_partial_days_do_not_trigger_abort(self):
        def partial(inst, d, hours, **k): return dukascopy.HourFetch([qbar(day_bounds(d)[0])], [5], False, "503")
        with tempfile.TemporaryDirectory() as root, mock.patch.object(dukascopy, "fetch_hours", side_effect=partial) as m:
            r = cli.fetch_range(root, "EURUSD", date(2025, 3, 10), date(2025, 3, 14), cooldown=0)
        self.assertEqual((m.call_count, r.incomplete), (5, 5))

    def test_exit_code_policy_recent_problems_ok_old_problems_red(self):
        yday = cli._yesterday()
        def partial(inst, d, hours, **k): return dukascopy.HourFetch([qbar(day_bounds(d)[0])], [5], False, "503")
        with tempfile.TemporaryDirectory() as root, mock.patch.object(dukascopy, "fetch_hours", side_effect=partial):
            recent = cli.main(["backfill", "--root", root, "--symbols", "EURUSD", "--start", str(yday), "--end", str(yday)])
        self.assertEqual(recent, 0)                                         # yesterday partial: heals on next run, not red
        old_day = yday - timedelta(days=10)
        if old_day.weekday() == 5: old_day -= timedelta(days=1)
        with tempfile.TemporaryDirectory() as root, mock.patch.object(dukascopy, "fetch_hours", side_effect=partial):
            old = cli.main(["backfill", "--root", root, "--symbols", "EURUSD", "--start", str(old_day), "--end", str(old_day)])
        self.assertEqual(old, 1)

    def test_check_command_mentions_partial_days(self):
        yday = cli._yesterday()
        with tempfile.TemporaryDirectory() as root:
            write_day(root, "EURUSD", yday, [qbar(day_bounds(yday)[0])], missing_hours=[3])
            import io, contextlib
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                cli.main(["check", "--root", root, "--symbols", "EURUSD", "--days", "3"])
        self.assertIn("1 partial day(s)", buf.getvalue())



class ClosedMarketAndBudget(unittest.TestCase):
    def test_expected_hours(self):
        self.assertEqual(dukascopy.expected_hours(date(2025, 3, 8)), [])                     # Saturday
        self.assertEqual(dukascopy.expected_hours(date(2025, 3, 9)), [20, 21, 22, 23])       # Sunday
        self.assertEqual(dukascopy.expected_hours(date(2025, 3, 10)), list(range(24)))       # Monday
        self.assertEqual(dukascopy.expected_hours(date(2025, 3, 9), "crypto"), list(range(24)))

    def test_sunday_only_requests_evening_hours(self):
        seen = []
        def getter(url): seen.append(hour_of(url)); return None
        dukascopy.fetch_hours(EUR, date(2025, 3, 9), getter=getter, delay=0)
        self.assertEqual(seen, [20, 21, 22, 23])

    def test_sidecar_listing_only_closed_hours_is_cleaned_without_fetching(self):
        sun = date(2025, 3, 9)
        with tempfile.TemporaryDirectory() as root, mock.patch.object(dukascopy, "fetch_hours") as m:
            write_day(root, "EURUSD", sun, [qbar(day_bounds(sun)[0] + 22 * 3600)], missing_hours=[0, 1, 6])
            r = cli.fetch_range(root, "EURUSD", sun, sun, cooldown=0)
            self.assertEqual(m.call_count, 0); self.assertEqual((r.ok, r.problem_days), (1, []))
            self.assertEqual(read_missing(root, "EURUSD", sun), [])

    def test_sidecar_with_open_and_closed_hours_fetches_only_open_ones(self):
        sun = date(2025, 3, 9); s = day_bounds(sun)[0]
        with tempfile.TemporaryDirectory() as root, mock.patch.object(dukascopy, "fetch_hours",
                return_value=dukascopy.HourFetch([qbar(s + 21 * 3600)], [], False)) as m:
            write_day(root, "EURUSD", sun, [qbar(s + 22 * 3600)], missing_hours=[3, 21])
            cli.fetch_range(root, "EURUSD", sun, sun, cooldown=0)
            self.assertEqual(m.call_args[0][2], [21])

    def test_default_getter_fails_fast(self):
        with mock.patch.object(http, "get", return_value=b"x") as g:
            dukascopy._default_get("http://x")
        g.assert_called_once_with("http://x", retries=1, timeout=15)

    def test_time_budget_stops_and_records_remaining_days(self):
        ticks = iter(range(0, 10_000, 100))                      # fake clock: +100 s every call
        def fake(inst, d, hours, **k): return dukascopy.HourFetch([qbar(day_bounds(d)[0])], [], False)
        with tempfile.TemporaryDirectory() as root, mock.patch.object(dukascopy, "fetch_hours", side_effect=fake) as m:
            r = cli.fetch_range(root, "EURUSD", date(2025, 3, 10), date(2025, 3, 14), cooldown=0,
                                budget_seconds=250, clock=lambda: next(ticks))
        self.assertLess(m.call_count, 5); self.assertGreaterEqual(m.call_count, 1)
        self.assertEqual(len(set(r.problem_days)) + r.ok, 5)        # every day is either done or flagged for next run

    def test_binance_runs_before_dukascopy(self):
        order = []
        def fake_fetch(root, symbol, start, end, **k): order.append(symbol); return cli.RangeResult()
        with mock.patch.object(cli, "fetch_range", side_effect=fake_fetch):
            cli.main(["update", "--root", "x", "--symbols", "EURUSD", "XAUUSD", "BTCUSDT"])
        self.assertEqual(order[0], "BTCUSDT")

    def test_budget_zero_means_unlimited(self):
        with mock.patch.object(cli, "fetch_range", return_value=cli.RangeResult()) as m:
            cli.main(["update", "--root", "x", "--symbols", "BTCUSDT", "--budget-minutes", "0"])
        self.assertIsNone(m.call_args.kwargs["budget_seconds"])
        with mock.patch.object(cli, "fetch_range", return_value=cli.RangeResult()) as m:
            cli.main(["update", "--root", "x", "--symbols", "BTCUSDT"])
        self.assertEqual(m.call_args.kwargs["budget_seconds"], 1800.0)

if __name__ == "__main__":
    unittest.main()
