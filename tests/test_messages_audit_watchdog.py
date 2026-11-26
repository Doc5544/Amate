import unittest
from amate.messages import Message, MessageError
from amate.audit import chain_hash, verify_chain, GENESIS
from amate.watchdog import evaluate_heartbeats

class Msgs(unittest.TestCase):
    def test_roundtrip(self):
        m = Message("strategy", "risk", "t1", {"a": 1}, proposal_id="p1")
        self.assertEqual(Message.from_json(m.to_json()).payload, {"a": 1})
    def test_unknown_agent(self):
        with self.assertRaises(MessageError): Message("strategy", "nobody", "t", {}).validate()
    def test_execution_only_from_risk(self):
        with self.assertRaises(MessageError): Message("strategy", "execution", "t", {}).validate()
        Message("risk", "execution", "t", {}).validate()
    def test_naive_timestamp_rejected(self):
        with self.assertRaises(MessageError):
            Message("risk", "execution", "t", {}, expires_at_utc="2026-01-01T00:00:00").validate()
    def test_malformed(self):
        with self.assertRaises(MessageError): Message.from_json('{"bogus": 1}')

class Audit(unittest.TestCase):
    def _chain(self):
        recs, prev = [], GENESIS
        for i in range(4):
            r = {"i": i, "what": "x"}; h = chain_hash(prev, r); recs.append((r, h)); prev = h
        return recs
    def test_valid(self): self.assertIsNone(verify_chain(self._chain()))
    def test_tamper_detected(self):
        c = self._chain(); c[2] = ({"i": 2, "what": "EDITED"}, c[2][1])
        self.assertEqual(verify_chain(c), 2)
    def test_deletion_detected(self):
        c = self._chain(); del c[1]
        self.assertEqual(verify_chain(c), 1)

class Watchdog(unittest.TestCase):
    def test_all_fresh(self):
        v = evaluate_heartbeats(100, {"market_intel": 95, "risk": 90, "execution": 99})
        self.assertFalse(v.halt_entries)
    def test_stale_and_missing(self):
        v = evaluate_heartbeats(100, {"market_intel": 10, "risk": 99})
        self.assertEqual(v.stale, ["execution", "market_intel"]); self.assertTrue(v.halt_entries)

if __name__ == "__main__":
    unittest.main()
