import unittest
from decimal import Decimal as D
from amate.config import RiskLimits
from amate.risk.limits import AccountState, check_new_entry

LIM = RiskLimits()

def st(**kw):
    base = dict(equity=D("10000"), day_start_equity=D("10000"), week_start_equity=D("10000"),
                peak_equity=D("10000"), open_positions=0, open_risk=D("0"), consecutive_losses=0,
                data_age_seconds=1.0, broker_ok=True, kill_switch=False)
    base.update(kw); return AccountState(**base)

class Limits(unittest.TestCase):
    def test_clean_state_allows(self):
        self.assertEqual(check_new_entry(st(), D("50"), LIM), [])
    def test_kill_switch(self):
        self.assertIn("kill switch active", check_new_entry(st(kill_switch=True), D("50"), LIM))
    def test_stale_data_and_broker_fail_closed(self):
        r = check_new_entry(st(data_age_seconds=60, broker_ok=False), D("50"), LIM)
        self.assertIn("market data stale", r); self.assertIn("broker connectivity unreliable", r)
    def test_negative_data_age_is_stale(self):
        self.assertIn("market data stale", check_new_entry(st(data_age_seconds=-1), D("50"), LIM))
    def test_daily_loss(self):
        self.assertIn("daily loss limit reached", check_new_entry(st(equity=D("9800")), D("50"), LIM))
    def test_drawdown(self):
        r = check_new_entry(st(equity=D("9200"), peak_equity=D("10000"), day_start_equity=D("9200"),
                               week_start_equity=D("9200")), D("50"), LIM)
        self.assertIn("max drawdown limit reached", r)
    def test_open_risk_cap(self):
        self.assertIn("total open risk limit exceeded", check_new_entry(st(open_risk=D("120")), D("50"), LIM))
    def test_position_and_loss_streak(self):
        r = check_new_entry(st(open_positions=3, consecutive_losses=4), D("50"), LIM)
        self.assertIn("max open positions reached", r); self.assertIn("consecutive loss limit reached", r)

if __name__ == "__main__":
    unittest.main()
