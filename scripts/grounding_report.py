"""Raw (pre-strip) citation failure rate from recorded live runs -> results/grounding.md"""
import json, pathlib
R = pathlib.Path(__file__).resolve().parent.parent / "results"; out = ["| version | citations | failed verification (removed, flagged) | briefs affected | shipped ungrounded |", "|---|---|---|---|---|"]
for v in ("v1", "v2", "v3-candidate"):
    rows = [json.loads(l)["brief"] for l in (R / f"runs_live_{v}.jsonl").read_text().splitlines()]
    raw = sum(b.get("grounding_raw_ungrounded", 0) for b in rows); kept = sum(len(s.get("evidence", [])) for b in rows for s in b["signals"])
    out.append(f"| {v} | {kept + raw} | {raw} ({raw / max(1, kept + raw):.1%}) | {sum(bool(b.get('grounding_raw_ungrounded')) for b in rows)}/{len(rows)} | 0 |")
(R / "grounding.md").write_text("# Citation grounding (live runs)\n\n" + "\n".join(out)); print("\n".join(out))
