import unittest
from decimal import Decimal as D
from amate.risk.sizing import InstrumentSpec, compute_position_size, floor_to_step

# EURUSD, USD account: 1 lot = 100,000 units, tick (pip fraction) 0.00001, tick value $1.00 per lot per tick (100,000 x 0.00001)
EURUSD = InstrumentSpec("EURUSD", D("0.00001"), D("1.00"), D("0.01"), D("0.01"), D("50"))
# XAUUSD: 1 lot = 100 oz, tick 0.01 -> $1.00 per lot per tick (broker-dependent, verify)
GOLD = InstrumentSpec("XAUUSD", D("0.01"), D("1.00"), D("0.01"), D("0.01"), D("20"))
# BTCUSDT spot: size in BTC, tick 0.01, tick value $0.01 per BTC per tick
BTC = InstrumentSpec("BTCUSDT", D("0.01"), D("0.01"), D("0.0001"), D("0.0001"), D("10"))

def size(spec, **kw):
    base = dict(equity=D("10000"), risk_pct=D("0.5"), max_risk_pct=D("1"), cost_per_unit=D("0"))
    base.update(kw)
    return compute_position_size(spec=spec, **base)

class Sizing(unittest.TestCase):
    def test_eurusd_known_answer(self):
        # risk $50; stop 10 pips = 100 ticks -> $100 per lot -> 0.50 lots
        r = size(EURUSD, side="long", entry=D("1.10000"), stop=D("1.09900"))
        self.assertTrue(r.ok); self.assertEqual(r.size, D("0.50")); self.assertEqual(r.loss_at_stop, D("50.00"))

    def test_gold_known_answer(self):
        # risk $50; stop $5.00 = 500 ticks -> $500 per lot -> 0.10 lots
        r = size(GOLD, side="long", entry=D("2650.00"), stop=D("2645.00"))
        self.assertEqual(r.size, D("0.10")); self.assertEqual(r.loss_at_stop, D("50.00"))

    def test_costs_reduce_size(self):
        r = size(EURUSD, side="long", entry=D("1.10000"), stop=D("1.09900"), cost_per_unit=D("2"))
        # per lot loss = 100 + 2 = 102 -> 50/102 = 0.4901 -> 0.49
        self.assertEqual(r.size, D("0.49")); self.assertLessEqual(r.loss_at_stop, r.risk_budget)

    def test_btc_short(self):
        r = size(BTC, side="short", entry=D("60000"), stop=D("60100"))
        # distance 100 = 10000 ticks * 0.01 = $100 per BTC -> 50/100 = 0.5 BTC
        self.assertEqual(r.size, D("0.5000"))

    def test_never_exceeds_budget(self):
        for stop in ("1.09987", "1.09913", "1.09421", "1.09999"):
            r = size(EURUSD, side="long", entry=D("1.10000"), stop=D(stop), cost_per_unit=D("0.37"))
            if r.ok: self.assertLessEqual(r.loss_at_stop, r.risk_budget)

    def test_rejections(self):
        self.assertFalse(size(EURUSD, side="long", entry=D("1.1"), stop=D("1.2")).ok)
        self.assertFalse(size(EURUSD, side="short", entry=D("1.1"), stop=D("1.0")).ok)
        self.assertFalse(size(EURUSD, side="long", entry=D("1.1"), stop=D("1.1")).ok)
        self.assertFalse(size(EURUSD, side="long", entry=D("1.1"), stop=D("1.09"), risk_pct=D("2")).ok)
        self.assertFalse(size(EURUSD, side="long", entry=D("1.1"), stop=D("1.09"), equity=D("0")).ok)
        self.assertFalse(size(EURUSD, side="buy", entry=D("1.1"), stop=D("1.09")).ok)

    def test_below_min_size_rejected(self):
        r = size(EURUSD, side="long", entry=D("1.1"), stop=D("0.5"), equity=D("100"))
        self.assertFalse(r.ok)

    def test_floor_to_step(self):
        self.assertEqual(floor_to_step(D("0.379"), D("0.01")), D("0.37"))

if __name__ == "__main__":
    unittest.main()
