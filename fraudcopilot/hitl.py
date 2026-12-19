"""Human-in-the-loop checkpoint. The agent can only ENQUEUE a brief. Finalising requires an analyst sign-off call.
Nothing in this package can approve/decline/move money: there is no such code path."""
import json, pathlib, time

class ReviewQueue:
    def __init__(self, out_dir):
        self.dir = pathlib.Path(out_dir); self.dir.mkdir(parents=True, exist_ok=True)
        self.pending, self.decisions, self.cycles = {}, [], {}

    def submit(self, brief):
        self.pending[brief["alert_id"]] = brief
        with open(self.dir / "review_queue.jsonl", "a") as f:
            f.write(json.dumps({"alert_id": brief["alert_id"], "recommendation": brief["recommendation"], "status": "pending"}) + "\n")

    def request_changes(self, alert_id, analyst, feedback):
        """Analyst rejects the brief. Returns the new cycle number (1..); the caller re-runs the agent via Copilot.revise()."""
        self.pending.pop(alert_id)
        self.cycles[alert_id] = self.cycles.get(alert_id, 0) + 1
        with open(self.dir / "decisions.jsonl", "a") as f:
            f.write(json.dumps({"alert_id": alert_id, "analyst": analyst, "event": "changes_requested", "cycle": self.cycles[alert_id], "feedback": feedback[:500], "ts": time.time()}) + "\n")
        return self.cycles[alert_id]

    def signoff(self, alert_id, analyst, decision, note=""):
        if decision not in ("approve", "decline", "escalate"):
            raise ValueError("decision must be approve|decline|escalate")
        brief = self.pending.pop(alert_id)
        rec = {"alert_id": alert_id, "analyst": analyst, "final_action": decision, "agreed_with_copilot": decision == brief["recommendation"],
               "note": note, "ts": time.time()}
        self.decisions.append(rec)
        with open(self.dir / "decisions.jsonl", "a") as f:
            f.write(json.dumps(rec) + "\n")
        return rec
