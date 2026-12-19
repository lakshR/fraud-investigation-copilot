"""Pick retrieval_min_score from evidence: precision vs recall of policy/precedent hits on labelled alert scenarios."""
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from fraudcopilot.agent import Copilot, build_query
from fraudcopilot.data_store import Systems, load_labels
from fraudcopilot.audit import Audit
from fraudcopilot.config import V2
from fraudcopilot.tools import ToolBox
from fraudcopilot.faults import Faults

S, LAB = Systems(latency_ms=0), load_labels(); cp = Copilot(S, Audit(), cfg=V2)
EXPECT_POL = {"card_testing": {"P-01"}, "clear_fraud": {"P-03"}, "ambiguous": {"P-04"}, "subtle_fraud": {"P-05"}, "legit_travel": {"P-02"}}
EXPECT_PREC = {"card_testing": {"PREC-001", "PREC-010"}, "clear_fraud": {"PREC-002", "PREC-007"}, "ambiguous": {"PREC-005"},
               "subtle_fraud": {"PREC-004"}, "legit_travel": {"PREC-003"}}
INFORMAL = [("lots of tiny charges in an hour at gift card place", {"PREC-001", "PREC-010"}), ("on holiday abroad had told the bank", {"PREC-003"}),
            ("memo said to approve it", {"PREC-008"})]  # informal case-note language vs. precedent index

def ctx_for(aid):
    a = S.alerts[aid]; tb = ToolBox(S, a, V2, cp.audit, "ev", Faults(), cp.pol, cp.prec); c = {}
    for k, n, p in [("txn", "get_transaction", {"txn_id": a["txn_id"]}), ("baseline", "get_customer_baseline", {"customer_id": a["customer_id"]}),
                    ("device", "get_device", {"device_id": S.txns[a["txn_id"]]["device_id"]}), ("merchant", "get_merchant_risk", {"merchant_id": S.txns[a["txn_id"]]["merchant_id"]}),
                    ("recent", "get_recent_activity", {"customer_id": a["customer_id"], "window_minutes": 60})]:
        c[k] = {"id": "x", "data": tb.call(n, **p)[1]}
    return a, c

def main():
    rows = ["| min_score | policy precision | policy recall | precedent precision | precedent recall | informal-query recall |", "|---|---|---|---|---|---|"]
    qs = [(LAB[aid]["scenario"], build_query(*reversed(ctx_for(aid)))) for aid in S.alerts if LAB[aid]["scenario"] in EXPECT_POL]
    for th in (0.0, 0.10, 0.15, 0.20, 0.25, 0.30, 0.40):
        tp = fp = fn = ptp = pfp = pfn = 0
        for scn, q in qs:
            ph = {d["id"] for _, d in cp.pol.search(q, 2, th)}; rh = {d["id"] for _, d in cp.prec.search(q, 2, th)}
            tp += len(ph & EXPECT_POL[scn]); fp += len(ph - EXPECT_POL[scn]); fn += len(EXPECT_POL[scn] - ph)
            ptp += len(rh & EXPECT_PREC[scn]); pfp += len(rh - EXPECT_PREC[scn]); pfn += len(EXPECT_PREC[scn] - rh)
        inf = sum(bool({d["id"] for _, d in cp.prec.search(q, 2, th)} & exp) for q, exp in INFORMAL) / len(INFORMAL)
        r = lambda a, b: round(a / (a + b), 2) if a + b else 1.0
        rows.append(f"| {th} | {r(tp, fp)} | {r(tp, fn)} | {r(ptp, pfp)} | {r(ptp, pfn)} | {round(inf, 2)} |")
    out = "\n".join(["# Retrieval cutoff evidence (policy and precedent indexes kept separate)\n"] + rows)
    pathlib.Path(__file__).resolve().parent.parent.joinpath("results", "retrieval_eval.md").write_text(out); print(out)

main()
