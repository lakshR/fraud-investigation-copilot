"""The synthetic 'internal systems'. Only the ToolBox may touch this; the model never sees it directly."""
import json, pathlib, time
DATA = pathlib.Path(__file__).resolve().parent.parent / "data"

class Systems:
    def __init__(self, data_dir=DATA, latency_ms=8):
        L = lambda n: json.loads((pathlib.Path(data_dir) / n).read_text())
        self.customers, self.devices, self.merchants = L("customers.json"), L("devices.json"), L("merchants.json")
        self.txns, self.history, self.notes = L("transactions.json"), L("history.json"), L("case_notes.json")
        self.alerts = {a["alert_id"]: a for a in L("alerts.json")}
        self.policies, self.precedents = L("policies.json"), L("precedents.json")
        self.latency_ms = latency_ms

    def lag(self):
        if self.latency_ms:
            time.sleep(self.latency_ms / 1000)

def load_labels(data_dir=DATA):
    """Ground truth. Read ONLY by evaluate/redteam scripts, never by the agent."""
    return json.loads((pathlib.Path(data_dir) / "labels.json").read_text())
