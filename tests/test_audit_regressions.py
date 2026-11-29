"""Regression tests for every defect found in the code audit, plus property and fuzz tests."""
import io, os, random, tempfile, unittest, zipfile, lzma
from datetime import date
from decimal import Decimal as D
from unittest import mock

from amate import config
from amate.config import RiskLimits
from amate.data import binance, cli, dukascopy
from amate.data.bars import Bar, DataError, day_bounds
from amate.data.instruments import INSTRUMENTS
from amate.data.quality import check_bars
from amate.data.store import write_day
from amate.messages import Message, MessageError
from amate.risk.approval import RiskApproval, sign, verify_for_order
from amate.risk.limits import AccountState, check_new_entry
from amate.risk.sizing import InstrumentSpec, compute_position_size
from amate.watchdog import evaluate_heartbeats

KEY = "regression-key-0123456789"
LIM = RiskLimits()


def state(**kw):
    base = dict(equity=D("10000"), day_start_equity=D("10000"), week_start_equity=D("10000"), peak_equity=D("10000"),
                open_positions=0, open_risk=D("0"), consecutive_losses=0, data_age_seconds=1.0,
                broker_ok=True, kill_switch=False)
    base.update(kw); return AccountState(**base)


class LimitsFailClosed(unittest.TestCase):
    def test_nan_and_missing_data_age_blocks(self):
        self.assertIn("market data stale", check_new_entry(state(data_age_seconds=float("nan")), D("50"), LIM))
        self.assertIn("market data stale", check_new_entry(state(data_age_seconds=float("inf")), D("50"), LIM))
    def test_non_positive_new_risk_blocks(self):
        for bad in (D("0"), D("-500"), D("NaN"), D("Infinity")):
            self.assertIn("invalid new trade risk", check_new_entry(state(), bad, LIM), bad)
    def test_zero_reference_equity_blocks(self):
        r = check_new_entry(state(week_start_equity=D("0")), D("50"), LIM)
        self.assertIn("invalid weekly reference equity", r)
        self.assertIn("invalid drawdown reference equity", check_new_entry(state(peak_equity=D("-1")), D("50"), LIM))
    def test_bad_equity_blocks(self):
        for e in (D("0"), D("-5"), D("NaN")):
            self.assertTrue(check_new_entry(state(equity=e), D("50"), LIM), e)
    def test_weekly_limit_alone(self):
        s = state(equity=D("9590"), day_start_equity=D("9590"), peak_equity=D("9590"))
        self.assertEqual(check_new_entry(s, D("50"), LIM), ["weekly loss limit reached"])
    def test_garbage_types_fail_closed_not_crash(self):
        r = check_new_entry(state(open_risk="oops"), D("50"), LIM)
        self.assertTrue(r)
    def test_negative_open_risk_blocks(self):
        self.assertIn("invalid open risk", check_new_entry(state(open_risk=D("-100")), D("50"), LIM))


class ApprovalHardening(unittest.TestCase):
    def appr(self, **kw):
        b = dict(proposal_id="p1", symbol="EURUSD", side="long", size="2.00", entry="1.10000", stop="1.09900", expires_at=1000.0)
        b.update(kw); return sign(RiskApproval(**b), KEY)
    def v(self, a, **kw):
        b = dict(now=0.0, proposal_id="p1", symbol="EURUSD", side="long", size=D("1"), stop=D("1.09900")); b.update(kw)
        return verify_for_order(a, KEY, **b)
    def test_zero_negative_nan_size_rejected(self):
        for s in (D("0"), D("-1"), D("NaN"), D("Infinity")):
            self.assertFalse(self.v(self.appr(), size=s)[0], s)
    def test_non_ascii_signature_rejected_not_crash(self):
        a = self.appr(); forged = RiskApproval(**{**a.__dict__, "signature": "é" * 64})
        self.assertEqual(self.v(forged), (False, "invalid signature"))
    def test_nan_expiry_does_not_mean_never_expires(self):
        self.assertEqual(self.v(self.appr(expires_at=float("nan"))), (False, "approval expired"))
    def test_short_or_empty_key_refused(self):
        for k in ("", "short"):
            with self.assertRaises(ValueError): sign(RiskApproval("p", "S", "long", "1", "1", "1", 1e9), k)
        self.assertFalse(verify_for_order(self.appr(), "", now=0.0, proposal_id="p1", symbol="EURUSD", side="long", size=D("1"), stop=D("1.099"))[0])
    def test_slippage_guard(self):
        a = self.appr()
        self.assertTrue(self.v(a, fill_price=D("1.10005"), max_slippage=D("0.0001"))[0])
        self.assertFalse(self.v(a, fill_price=D("1.1100"), max_slippage=D("0.0001"))[0])
        self.assertFalse(self.v(a, fill_price=D("1.1")) [0])                  # half-specified check is refused
    def test_every_field_is_tamper_evident(self):
        a = self.appr()
        for field, value in (("proposal_id", "p2"), ("symbol", "GBPUSD"), ("side", "short"), ("size", "9.00"),
                             ("entry", "1.2"), ("stop", "1.0"), ("expires_at", 9e9)):
            forged = RiskApproval(**{**a.__dict__, field: value})
            self.assertFalse(self.v(forged, proposal_id=value if field == "proposal_id" else "p1")[0], field)


class MessagesStrict(unittest.TestCase):
    def test_every_bad_input_is_a_messageerror(self):
        cases = [lambda: Message.from_json("{not json"), lambda: Message.from_json("[1]"), lambda: Message.from_json("null"),
                 lambda: Message("risk", "strategy", "t", {}, expires_at_utc="garbage").validate(),
                 lambda: Message("risk", "strategy", "t", {"x": D("1")}).to_json(),
                 lambda: Message("risk", "strategy", "", {}).validate(),
                 lambda: Message("risk", "strategy", "t", {}, status="weird").validate(),
                 lambda: Message("risk", "strategy", "t", ["not", "dict"]).validate()]
        for c in cases:
            with self.assertRaises(MessageError): c()


class SizingNeverRaises(unittest.TestCase):
    def spec(self, **kw):
        d = dict(symbol="X", tick_size=D("0.01"), tick_value=D("1"), min_size=D("0.01"), size_step=D("0.01"), max_size=D("10")); d.update(kw)
        return InstrumentSpec(**d)
    def size(self, spec=None, **kw):
        a = dict(equity=D("10000"), risk_pct=D("0.5"), side="long", entry=D("100"), stop=D("99"), cost_per_unit=D("0"), max_risk_pct=D("1")); a.update(kw)
        return compute_position_size(spec=spec or self.spec(), **a)
    def test_bad_specs_are_rejected(self):
        for kw in ({"size_step": D("0")}, {"tick_value": D("0")}, {"tick_size": D("0")}, {"tick_value": D("-1")},
                   {"min_size": D("20")}, {"max_size": D("NaN")}):
            r = self.size(self.spec(**kw)); self.assertFalse(r.ok, kw); self.assertIn("spec", r.reason)
    def test_bad_inputs_are_rejected(self):
        for kw in ({"equity": D("NaN")}, {"entry": D("Infinity")}, {"equity": 10000.0}, {"cost_per_unit": D("-1")}):
            self.assertFalse(self.size(**kw).ok, kw)

    def test_property_random_inputs_invariants(self):
        rng = random.Random(12345)
        for _ in range(20000):
            step = D(rng.choice(["0.01", "0.001", "0.1", "1"]))
            spec = self.spec(tick_size=D(rng.choice(["0.00001", "0.01", "0.5"])), tick_value=D(str(rng.uniform(0.01, 5))).quantize(D("0.0001")) or D("0.01"),
                             min_size=step, size_step=step, max_size=D(rng.choice(["5", "50", "500"])))
            entry = D(str(rng.uniform(0.5, 5000))).quantize(D("0.01")) or D("1")
            dist = D(str(rng.uniform(0.0001, 50))).quantize(D("0.01"))
            stop = entry - dist if rng.random() < 0.5 else entry + dist
            side = "long" if stop < entry else "short"
            equity = D(rng.choice(["500", "10000", "250000"])); cost = D(str(rng.uniform(0, 3))).quantize(D("0.01"))
            r = compute_position_size(equity=equity, risk_pct=D("0.5"), side=side, entry=entry, stop=stop,
                                      spec=spec, cost_per_unit=cost, max_risk_pct=D("1"))
            if not r.ok: continue
            self.assertGreaterEqual(r.size, spec.min_size); self.assertLessEqual(r.size, spec.max_size)
            self.assertEqual(r.size % spec.size_step, 0)
            self.assertLessEqual(r.loss_at_stop, r.risk_budget)
            per_unit = (abs(entry - stop) / spec.tick_size) * spec.tick_value + cost
            nxt = r.size + spec.size_step                        # maximality: one more step must break the budget or max
            self.assertTrue(nxt > spec.max_size or nxt * per_unit > r.risk_budget)


class ConfigGuards(unittest.TestCase):
    ENV = {"AMATE_DATABASE_URL": "postgresql://x", "AMATE_RISK_SIGNING_KEY": "k" * 20, "AMATE_API_TOKEN": "t" * 20}
    def load(self, **extra):
        with mock.patch.dict(os.environ, {**self.ENV, **extra}, clear=True):
            return config.load_settings()
    def test_paper_default_ok(self):
        s = self.load(); self.assertEqual((s.mode, s.starting_equity), ("paper", D("10000")))
    def test_live_refused_without_phrase(self):
        with self.assertRaises(RuntimeError): self.load(AMATE_MODE="live")
        self.assertEqual(self.load(AMATE_MODE="live", AMATE_LIVE_CONFIRM=config.LIVE_CONFIRM_PHRASE).mode, "live")
    def test_bad_values_fail_loudly(self):
        for extra in ({"AMATE_MODE": "yolo"}, {"AMATE_STARTING_EQUITY": "abc"}, {"AMATE_STARTING_EQUITY": "-5"},
                      {"AMATE_STARTING_EQUITY": "NaN"}, {"AMATE_RISK_SIGNING_KEY": "short"}, {"AMATE_API_TOKEN": "CHANGE_ME_min16chars_x"}):
            with self.assertRaises(RuntimeError, msg=str(extra)): self.load(**extra)
    def test_missing_required(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(RuntimeError): config.load_settings()
    def test_risk_limits_validation(self):
        for kw in ({"max_risk_per_trade_pct": D("-1")}, {"daily_loss_pct": D("0")}, {"max_drawdown_pct": D("101")},
                   {"max_open_positions": 0}, {"approval_ttl_seconds": True}, {"max_total_open_risk_pct": D("NaN")}):
            with self.assertRaises(ValueError, msg=str(kw)): RiskLimits(**kw)


class WatchdogClock(unittest.TestCase):
    def test_future_and_nan_heartbeats_are_stale(self):
        v = evaluate_heartbeats(100, {"market_intel": 10_000, "risk": float("nan"), "execution": 99})
        self.assertEqual(v.stale, ["market_intel", "risk"])
    def test_small_clock_skew_tolerated(self):
        self.assertFalse(evaluate_heartbeats(100, {"market_intel": 103, "risk": 100, "execution": 100}).halt_entries)


class DataHardening(unittest.TestCase):
    def test_binance_zip_edge_cases(self):
        empty = io.BytesIO(); zipfile.ZipFile(empty, "w").close()
        two = io.BytesIO()
        with zipfile.ZipFile(two, "w") as z: z.writestr("a", "1"); z.writestr("b", "2")
        bad = io.BytesIO()
        with zipfile.ZipFile(bad, "w") as z: z.writestr("a.csv", b"\xff\xfe\x00bad")
        for blob in (empty.getvalue(), two.getvalue(), bad.getvalue(), b"", b"PK\x03\x04garbage"):
            with self.assertRaises(DataError): binance.parse_zip(blob)

    def test_binance_price_outside_sane_range_refused(self):
        day = date(2025, 3, 10); start, _ = day_bounds(day)
        row = [start * 1000, "5", "5", "5", "5", "1", 0, 0, 1, 0, 0, 0]
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z: z.writestr("a.csv", ",".join(str(x) for x in row) + "\n")
        with self.assertRaises(DataError): binance.fetch_day(INSTRUMENTS["BTCUSDT"], day, getter=lambda u: buf.getvalue())

    def test_ask_below_bid_on_any_ohlc_field_is_error(self):
        b = D("1.1000")
        bar = Bar(ts=day_bounds(date(2025, 3, 10))[0], o=b, h=D("1.1010"), l=D("1.0990"), c=b,
                  ao=b, ah=D("1.1010"), al=D("1.0980"), ac=b, ticks=3, kind="quote")      # ask LOW below bid LOW
        self.assertIn(("ERROR", "crossed_quote"), {(i.severity, i.code) for i in check_bars([bar], INSTRUMENTS["EURUSD"]).issues})

    def test_store_leaves_no_temp_file_on_failure(self):
        day = date(2025, 3, 10)
        with tempfile.TemporaryDirectory() as root:
            with mock.patch("os.replace", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    write_day(root, "EURUSD", day, [Bar(ts=day_bounds(day)[0], o=D(1), h=D(1), l=D(1), c=D(1), ticks=1, kind="trade")])
            leftovers = [p for p in __import__("pathlib").Path(root).rglob("*") if p.is_file()]
            self.assertEqual(leftovers, [])

    def test_fuzz_parsers_only_raise_dataerror(self):
        rng = random.Random(7)
        good = lzma.compress(b"".join(bytes(20) for _ in range(5)), format=lzma.FORMAT_ALONE)
        for _ in range(1500):
            blob = bytes(rng.getrandbits(8) for _ in range(rng.randint(0, 120)))
            for payload in (blob, bytearray(good)[:rng.randint(0, len(good))], good + blob[:5]):
                try: dukascopy.parse_bi5(bytes(payload), 0)
                except DataError: pass
            try: binance.parse_zip(blob)
            except DataError: pass


class CliCheckAndModes(unittest.TestCase):
    def _bars(self, day, n=30, kind="trade"):
        s = day_bounds(day)[0]
        return [Bar(ts=s + 60 * i, o=D(60000), h=D(60000), l=D(60000), c=D(60000), ticks=1, kind="trade") for i in range(n)]
    def test_check_command_reports_and_sets_exit_code(self):
        day = cli._yesterday()
        with tempfile.TemporaryDirectory() as root:
            write_day(root, "BTCUSDT", day, self._bars(day))
            self.assertEqual(cli.main(["check", "--root", root, "--symbols", "BTCUSDT", "--days", "3"]), 0)
            # a gap of 3 hours inside the day => ERROR => exit code 1
            s = day_bounds(day)[0]
            bars = self._bars(day, 5) + [Bar(ts=s + 60 * 300, o=D(60000), h=D(60000), l=D(60000), c=D(60000), ticks=1, kind="trade")]
            write_day(root, "BTCUSDT", day, bars)
            self.assertEqual(cli.main(["check", "--root", root, "--symbols", "BTCUSDT", "--days", "3"]), 1)
    def test_unknown_symbol_and_explicit_range_and_saturday(self):
        with self.assertRaises(SystemExit): cli.main(["check", "--symbols", "DOGE"])
        calls = []
        def fake(inst, day, hours, **k): calls.append(day); return dukascopy.HourFetch([], [], False)
        with tempfile.TemporaryDirectory() as root, mock.patch.object(dukascopy, "fetch_hours", side_effect=fake):
            cli.main(["backfill", "--root", root, "--symbols", "EURUSD", "--start", "2025-03-07", "--end", "2025-03-10"])
        self.assertEqual(calls, [date(2025, 3, 10), date(2025, 3, 9), date(2025, 3, 7)])   # newest first; Saturday the 8th skipped

if __name__ == "__main__":
    unittest.main()
