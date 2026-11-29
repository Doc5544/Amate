import unittest
from decimal import Decimal as D
from amate.risk.approval import RiskApproval, sign, verify_for_order

KEY = "test-key-0123456789"
NOW = 1_000_000.0

def appr(**kw):
    base = dict(proposal_id="p1", symbol="EURUSD", side="long", size="2.00", entry="1.10000",
                stop="1.09900", expires_at=NOW + 10)
    base.update(kw); return sign(RiskApproval(**base), KEY)

def check(a, **kw):
    base = dict(now=NOW, proposal_id="p1", symbol="EURUSD", side="long", size=D("2.00"), stop=D("1.09900"))
    base.update(kw); return verify_for_order(a, KEY, **base)

class Approval(unittest.TestCase):
    def test_valid(self): self.assertEqual(check(appr()), (True, "ok"))
    def test_tampered_size(self):
        a = appr(); forged = RiskApproval(**{**a.__dict__, "size": "20.00"})
        self.assertEqual(check(forged), (False, "invalid signature"))
    def test_unsigned(self):
        self.assertFalse(check(RiskApproval("p1","EURUSD","long","2","1.1","1.09",NOW+10))[0])
    def test_wrong_key(self):
        self.assertFalse(verify_for_order(appr(), "other-key-0123456789", now=NOW, proposal_id="p1", symbol="EURUSD",
                                          side="long", size=D("2"), stop=D("1.099"))[0])
    def test_expired(self): self.assertEqual(check(appr(), now=NOW + 11), (False, "approval expired"))
    def test_mismatch(self): self.assertFalse(check(appr(), proposal_id="p2")[0])
    def test_oversize(self): self.assertFalse(check(appr(), size=D("2.01"))[0])
    def test_widened_stop_long(self): self.assertFalse(check(appr(), stop=D("1.09000"))[0])
    def test_widened_stop_short(self):
        a = appr(side="short", stop="1.10100")
        self.assertFalse(check(a, side="short", stop=D("1.11000"))[0])
    def test_tighter_stop_ok(self): self.assertTrue(check(appr(), stop=D("1.09950"))[0])

if __name__ == "__main__":
    unittest.main()
