import gzip, io, lzma, struct, tempfile, unittest, zipfile
from datetime import date
from decimal import Decimal as D
from amate.data import binance, dukascopy
from amate.data.bars import Bar, DataError, day_bounds
from amate.data.instruments import INSTRUMENTS
from amate.data.quality import check_bars
from amate.data.store import read_day, stored_days, write_day, day_path

DAY = date(2025, 3, 10)  # a Monday
START, _ = day_bounds(DAY)


def make_bi5(records):
    raw = b"".join(struct.pack(">IIIff", ms, ask, bid, 1.0, 1.0) for ms, ask, bid in records)
    return lzma.compress(raw, format=lzma.FORMAT_ALONE)


class Dukascopy(unittest.TestCase):
    def test_url_month_is_zero_based(self):
        self.assertTrue(dukascopy.hour_url("EURUSD", date(2025, 1, 5), 7).endswith("/EURUSD/2025/00/05/07h_ticks.bi5"))
        self.assertTrue(dukascopy.hour_url("EURUSD", date(2025, 12, 31), 23).endswith("/2025/11/31/23h_ticks.bi5"))

    def test_parse_and_aggregate(self):
        raw = make_bi5([(0, 110005, 110000), (30_000, 110010, 110004), (59_000, 110002, 109998),
                        (60_000, 110020, 110015)])
        ticks = dukascopy.parse_bi5(raw, START + 10 * 3600)
        bars = dukascopy.aggregate(ticks, 100000)
        self.assertEqual(len(bars), 2)
        b = bars[0]
        self.assertEqual((b.o, b.h, b.l, b.c), (D("1.10000"), D("1.10004"), D("1.09998"), D("1.09998")))
        self.assertEqual((b.ao, b.ah, b.al, b.ac), (D("1.10005"), D("1.10010"), D("1.10002"), D("1.10002")))
        self.assertEqual(b.ticks, 3); self.assertEqual(b.kind, "quote")
        self.assertEqual(bars[1].ts, START + 10 * 3600 + 60)

    def test_empty_and_corrupt(self):
        self.assertEqual(dukascopy.parse_bi5(b"", START), [])
        with self.assertRaises(DataError): dukascopy.parse_bi5(b"not lzma data", START)
        with self.assertRaises(DataError): dukascopy.parse_bi5(lzma.compress(b"x" * 21, format=lzma.FORMAT_ALONE), START)
        with self.assertRaises(DataError): dukascopy.parse_bi5(make_bi5([(3_600_000, 1, 1)]), START)

    def test_non_positive_quotes_skipped(self):
        self.assertEqual(len(dukascopy.parse_bi5(make_bi5([(0, 0, 100), (10, 101, 100)]), START)), 1)

    def test_fetch_day_with_fake_getter(self):
        hour10 = make_bi5([(0, 110005, 110000), (1000, 110006, 110001)])
        def getter(url):
            return hour10 if "/10h_ticks" in url else None
        bars = dukascopy.fetch_day(INSTRUMENTS["EURUSD"], DAY, getter=getter, workers=2, delay=0)
        self.assertEqual(len(bars), 1)

    def test_wrong_divisor_is_refused(self):
        # gold quoted ~2650.123 -> int 2650123 with divisor 1000. Wrong divisor (100000) gives 26.5 -> refused.
        hour = make_bi5([(0, 2650200, 2650123)])
        bad = INSTRUMENTS["XAUUSD"].__class__(**{**INSTRUMENTS["XAUUSD"].__dict__, "divisor": 100000})
        with self.assertRaises(DataError):
            dukascopy.fetch_day(bad, DAY, getter=lambda u: hour if "/05h_" in u else None, workers=1, delay=0)
        ok = dukascopy.fetch_day(INSTRUMENTS["XAUUSD"], DAY, getter=lambda u: hour if "/05h_" in u else None, workers=1, delay=0)
        self.assertEqual(ok[0].o, D("2650.123"))

    def test_network_failure_propagates(self):
        def boom(url): raise RuntimeError("net down")
        with self.assertRaises(RuntimeError):
            dukascopy.fetch_day(INSTRUMENTS["EURUSD"], DAY, getter=boom, workers=1, delay=0)


def make_zip(rows, header=False):
    buf = io.StringIO()
    if header: buf.write("open_time,open,high,low,close,volume,close_time,qv,count,tb,tq,ignore\n")
    for r in rows: buf.write(",".join(str(x) for x in r) + "\n")
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z: z.writestr("BTCUSDT-1m.csv", buf.getvalue())
    return out.getvalue()


class Binance(unittest.TestCase):
    def row(self, t, o="60000.00", h="60010.00", l="59990.00", c="60005.00"):
        return [t, o, h, l, c, "1.5", t + 59999, "90000", 120, "0.7", "42000", "0"]

    def test_url(self):
        self.assertEqual(binance.daily_url("BTCUSDT", date(2025, 3, 10)),
                         "https://data.binance.vision/data/spot/daily/klines/BTCUSDT/1m/BTCUSDT-1m-2025-03-10.zip")

    def test_milliseconds_and_microseconds(self):
        ms = binance.parse_zip(make_zip([self.row(START * 1000)]))
        us = binance.parse_zip(make_zip([self.row(START * 1_000_000)], header=True))
        self.assertEqual(ms[0].ts, START); self.assertEqual(us[0].ts, START)
        self.assertEqual(us[0].kind, "trade"); self.assertIsNone(us[0].ao); self.assertEqual(us[0].ticks, 120)

    def test_bad_inputs(self):
        with self.assertRaises(DataError): binance.parse_zip(b"nope")
        with self.assertRaises(DataError): binance.parse_zip(make_zip([self.row(START * 1000 + 5000)]))
        with self.assertRaises(DataError): binance.parse_zip(make_zip([[START * 1000, "x", "1", "1", "1", "1", 0, 0, 1]]))

    def test_fetch_missing_and_wrong_day(self):
        self.assertEqual(binance.fetch_day(INSTRUMENTS["BTCUSDT"], DAY, getter=lambda u: None), [])
        other = make_zip([self.row((START + 86400) * 1000)])
        with self.assertRaises(DataError): binance.fetch_day(INSTRUMENTS["BTCUSDT"], DAY, getter=lambda u: other)


def qbar(ts, bid="1.1000", ask="1.1001"):
    b, a = D(bid), D(ask)
    return Bar(ts=ts, o=b, h=b, l=b, c=b, ao=a, ah=a, al=a, ac=a, ticks=5, kind="quote")


class Store(unittest.TestCase):
    def test_roundtrip_idempotent_and_deterministic(self):
        bars = [qbar(START + 60 * i) for i in range(5)] + [qbar(START + 60)]   # duplicate minute
        with tempfile.TemporaryDirectory() as root:
            p = write_day(root, "EURUSD", DAY, bars)
            first = p.read_bytes()
            write_day(root, "EURUSD", DAY, bars)
            self.assertEqual(p.read_bytes(), first)                         # no spurious diffs
            back = read_day(root, "EURUSD", DAY)
            self.assertEqual(len(back), 5); self.assertEqual(back[0].ao, D("1.1001"))
            self.assertEqual(stored_days(root, "EURUSD"), [DAY])
            self.assertEqual(read_day(root, "EURUSD", date(2025, 3, 11)), [])

    def test_trade_bar_roundtrip(self):
        b = Bar(ts=START, o=D("1"), h=D("2"), l=D("1"), c=D("2"), ticks=9, kind="trade", volume=D("1.5"))
        with tempfile.TemporaryDirectory() as root:
            write_day(root, "BTCUSDT", DAY, [b])
            r = read_day(root, "BTCUSDT", DAY)[0]
            self.assertIsNone(r.ao); self.assertEqual(r.volume, D("1.5"))

    def test_bar_outside_day_refused(self):
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaises(DataError): write_day(root, "EURUSD", DAY, [qbar(START - 60)])


class Quality(unittest.TestCase):
    EUR = INSTRUMENTS["EURUSD"]
    def codes(self, bars, inst=None):
        return {(i.severity, i.code) for i in check_bars(bars, inst or self.EUR).issues}

    def test_clean(self):
        rep = check_bars([qbar(START + 60 * i) for i in range(100)], self.EUR)
        self.assertEqual(rep.issues, []); self.assertEqual(rep.coverage, 1.0)

    def test_gaps_tiers(self):
        self.assertIn(("INFO", "short_gap"), self.codes([qbar(START), qbar(START + 180)]))
        self.assertIn(("WARN", "gap"), self.codes([qbar(START), qbar(START + 60 * 31)]))
        self.assertIn(("ERROR", "long_gap"), self.codes([qbar(START), qbar(START + 60 * 200)]))

    def test_weekend_gap_expected_for_fx_not_crypto(self):
        fri = int(__import__("datetime").datetime(2025, 3, 14, 21, 55, tzinfo=__import__("datetime").timezone.utc).timestamp())
        sun = int(__import__("datetime").datetime(2025, 3, 16, 22, 5, tzinfo=__import__("datetime").timezone.utc).timestamp())
        self.assertEqual(self.codes([qbar(fri), qbar(sun)]), set())
        btc = lambda t: Bar(ts=t, o=D(60000), h=D(60000), l=D(60000), c=D(60000), ticks=1, kind="trade")
        self.assertIn(("ERROR", "long_gap"), self.codes([btc(fri), btc(sun)], INSTRUMENTS["BTCUSDT"]))

    def test_errors(self):
        crossed = Bar(ts=START, o=D("1.1"), h=D("1.1"), l=D("1.1"), c=D("1.1"), ao=D("1.0"), ah=D("1.0"),
                      al=D("1.0"), ac=D("1.0"), ticks=1, kind="quote")
        self.assertIn(("ERROR", "crossed_quote"), self.codes([crossed]))
        bad = Bar(ts=START, o=D("1.1"), h=D("1.0"), l=D("1.2"), c=D("1.1"), ticks=1, kind="trade")
        self.assertIn(("ERROR", "ohlc_inconsistent"), self.codes([bad]))
        self.assertIn(("ERROR", "order_or_duplicate"), self.codes([qbar(START + 60), qbar(START)]))
        zero = Bar(ts=START, o=D(0), h=D(1), l=D(0), c=D(1), ticks=1, kind="trade")
        self.assertIn(("ERROR", "non_positive_price"), self.codes([zero]))

    def test_large_move_and_wide_spread_warn(self):
        bars = [qbar(START + 60 * i) for i in range(30)]
        bars.append(qbar(START + 60 * 30, bid="1.2000", ask="1.2001"))
        self.assertIn(("WARN", "large_move"), self.codes(bars))
        bars = [qbar(START + 60 * i) for i in range(30)] + [qbar(START + 60 * 30, ask="1.1100")]
        self.assertIn(("WARN", "wide_spread"), self.codes(bars))



class HttpAndCli(unittest.TestCase):
    def _resp(self, body):
        from unittest import mock
        m = mock.MagicMock(); m.__enter__.return_value.read.return_value = body; return m

    def test_incomplete_read_is_retried_then_succeeds(self):
        import http.client as hc
        from unittest import mock
        from amate.data import http
        calls = []
        with mock.patch("urllib.request.urlopen", side_effect=[hc.IncompleteRead(b"x", 5), self._resp(b"data")]):
            out = http.get("http://x", retries=2, sleep=lambda s: calls.append(s))
        self.assertEqual(out, b"data"); self.assertEqual(len(calls), 1)

    def test_persistent_failure_becomes_fetcherror_not_crash(self):
        import http.client as hc
        from unittest import mock
        from amate.data import http
        with mock.patch("urllib.request.urlopen", side_effect=hc.IncompleteRead(b"x", 5)):
            with self.assertRaises(http.FetchError): http.get("http://x", retries=2, sleep=lambda s: None)
        with mock.patch("urllib.request.urlopen", side_effect=ConnectionResetError("reset")):
            with self.assertRaises(http.FetchError): http.get("http://x", retries=1, sleep=lambda s: None)

    def test_404_returns_none(self):
        import urllib.error
        from unittest import mock
        from amate.data import http
        err = urllib.error.HTTPError("http://x", 404, "nf", {}, None)
        with mock.patch("urllib.request.urlopen", side_effect=err):
            self.assertIsNone(http.get("http://x", sleep=lambda s: None))

    def test_circuit_breaker_stops_after_three_failures(self):
        from unittest import mock
        from amate.data import cli
        with tempfile.TemporaryDirectory() as root, mock.patch.object(dukascopy, "fetch_day", side_effect=RuntimeError("boom")):
            ok, failed = cli.fetch_range(root, "EURUSD", date(2025, 3, 10), date(2025, 3, 21))
        self.assertEqual((ok, failed), (0, 3))

    def test_success_resets_failure_streak(self):
        from unittest import mock
        from amate.data import cli
        calls = {"n": 0}
        def flaky(inst, day, **k):
            calls["n"] += 1
            if calls["n"] in (3, 6):
                return [qbar(day_bounds(day)[0])]
            raise RuntimeError("x")
        with tempfile.TemporaryDirectory() as root, mock.patch.object(dukascopy, "fetch_day", side_effect=flaky):
            ok, failed = cli.fetch_range(root, "EURUSD", date(2025, 3, 10), date(2025, 3, 14))
        self.assertEqual((ok, failed), (1, 4))   # day 3 succeeded and reset the streak; only 5 weekdays in range

    def test_one_failed_hour_stops_other_hours_quickly(self):
        calls = []
        def getter(url):
            calls.append(url)
            raise OSError("down")
        from amate.data.http import FetchError
        with self.assertRaises(OSError):
            dukascopy.fetch_day(INSTRUMENTS["EURUSD"], DAY, getter=getter, workers=1, delay=0)
        self.assertEqual(len(calls), 1)



class UpdateHeals(unittest.TestCase):
    def test_update_refills_missing_day_in_lookback(self):
        from unittest import mock
        from datetime import timedelta
        from amate.data import binance, cli
        yday = cli._yesterday()
        def fake(inst, day, **k):
            return [Bar(ts=day_bounds(day)[0], o=D(60000), h=D(60000), l=D(60000), c=D(60000), ticks=1, kind="trade")]
        with tempfile.TemporaryDirectory() as root, mock.patch.object(binance, "fetch_day", side_effect=fake) as m:
            self.assertEqual(cli.main(["update", "--root", root, "--symbols", "BTCUSDT"]), 0)
            self.assertEqual(m.call_count, cli.LOOKBACK_DAYS)
            hole = yday - timedelta(days=3)
            day_path(root, "BTCUSDT", hole).unlink()
            m.reset_mock()
            self.assertEqual(cli.main(["update", "--root", root, "--symbols", "BTCUSDT"]), 0)
            self.assertEqual(m.call_count, 1)                      # only the hole is re-fetched
            self.assertTrue(day_path(root, "BTCUSDT", hole).exists())

if __name__ == "__main__":
    unittest.main()
