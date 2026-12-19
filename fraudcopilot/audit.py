"""Append-only log of every tool call (evidence for evaluation, red-team and grounding checks)."""
import json, pathlib

class Audit:
    def __init__(self, path=None):
        self.records, self.path = [], path
        if path:
            pathlib.Path(path).parent.mkdir(parents=True, exist_ok=True)

    def log(self, rec):
        self.records.append(rec)
        if self.path:
            with open(self.path, "a") as f:
                f.write(json.dumps(rec, default=str) + "\n")

    def get(self, call_id):
        return next((r for r in self.records if r["call_id"] == call_id), None)

    def for_run(self, run_id):
        return [r for r in self.records if r["run_id"] == run_id]
