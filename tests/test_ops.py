import sys, pathlib, tempfile, unittest
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from fraudcopilot.agent import Copilot
from fraudcopilot.data_store import Systems
from fraudcopilot.audit import Audit
from fraudcopilot.registry import Registry
from fraudcopilot.hitl import ReviewQueue
from fraudcopilot.ops import Ingestion, Metrics, BudgetGovernor, feedback_report, validate_alert, PayloadRejected

def stack(gov=None):
    t = pathlib.Path(tempfile.mkdtemp()); s = Systems(latency_ms=0); q = ReviewQueue(t); reg = Registry(t / "r.json", "v2"); m = Metrics()
    cp = Copilot(s, Audit(), registry=reg, queue=q, mode="sim")
    return s, q, m, Ingestion(cp, reg, t, gov, metrics=m)

class T(unittest.TestCase):
    def test_idempotent(self):
        s, q, m, ing = stack(); ev = dict(s.alerts["ALR-001"])
        self.assertEqual(ing.handle(ev)["status"], "processed"); self.assertEqual(ing.handle(ev)["status"], "duplicate"); self.assertEqual(m.snapshot()["alerts"], 1)

    def test_bad_payload_dead_lettered(self):
        s, q, m, ing = stack(); ev = dict(s.alerts["ALR-001"]); ev["memo"] = "extra field"
        self.assertEqual(ing.handle(ev)["status"], "dead_letter"); self.assertEqual(len(ing.dlq), 1)
        with self.assertRaises(PayloadRejected): validate_alert({**s.alerts["ALR-001"], "amount": -5})

    def test_budget_degrades_then_exhausts(self):
        gov = BudgetGovernor(0.0001, 0.0002); s, q, m, ing = stack(gov)
        r1 = ing.handle(dict(s.alerts["ALR-009"])); self.assertEqual(r1["brief"]["budget_state"], "normal")
        r2 = ing.handle(dict(s.alerts["ALR-010"])); self.assertIn(r2["brief"]["budget_state"], ("degraded", "exhausted"))
        gov.spent = 1.0; r3 = ing.handle(dict(s.alerts["ALR-011"]))
        self.assertTrue(r3["brief"]["fallback_used"]); self.assertEqual(r3["brief"]["budget_state"], "exhausted"); self.assertNotEqual(r3["brief"]["recommendation"], "approve")

    def test_feedback_and_alert_rules(self):
        s, q, m, ing = stack(); b = ing.handle(dict(s.alerts["ALR-001"]))["brief"]
        q.signoff("ALR-001", "a", "escalate"); rep = feedback_report(q.decisions, {"ALR-001": b})
        self.assertEqual(rep["agreement_rate"], 0.0); self.assertEqual(rep["copilot_approved_but_analyst_disagreed"], 1)
        m.briefs[0]["fallback_used"] = True; self.assertTrue(any("fallback" in a for a in m.alerts()))

if __name__ == "__main__": unittest.main()

class LoopTests(unittest.TestCase):
    def test_rejection_loop_is_capped_and_learning(self):
        s, q, m, ing = stack(); cp = ing.cp
        b = cp.investigate("ALR-009")                                     # v2, submitted
        for cycle in (1, 2, 3):
            self.assertEqual(q.request_changes("ALR-009", "an", "check velocity"), cycle)
            b = cp.revise("ALR-009", "check velocity", cycle); self.assertFalse(b.get("manual_authoring"))
        self.assertEqual(q.request_changes("ALR-009", "an", "again"), 4)
        b = cp.revise("ALR-009", "again", 4)
        self.assertTrue(b["manual_authoring"]); self.assertTrue(b["fallback_used"]); self.assertNotEqual(b["recommendation"], "approve")
    def test_learning_from_override_is_structured_only(self):
        s, q, m, ing = stack(); cp = ing.cp; b = cp.investigate("ALR-009", submit=False); n = len(cp.prec.docs)
        self.assertIsNone(cp.learn_from(b, b["recommendation"]))
        doc = cp.learn_from(b, "decline"); self.assertEqual(len(cp.prec.docs), n + 1); self.assertEqual(doc["source"], "analyst_override")
