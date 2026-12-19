"""Version registry: promote, gate, rollback. The active version is read per-alert so a rollback takes effect live."""
import json, pathlib
from .config import REGISTRY

class Registry:
    def __init__(self, path, initial="v1"):
        self.path = pathlib.Path(path)
        if not self.path.exists():
            self._write({"active": initial, "history": [initial]})

    def _read(self): return json.loads(self.path.read_text())
    def _write(self, s): self.path.parent.mkdir(parents=True, exist_ok=True); self.path.write_text(json.dumps(s, indent=1))

    @property
    def active_name(self): return self._read()["active"]
    def active(self): return REGISTRY[self.active_name]

    def promote(self, name):
        if name not in REGISTRY: raise KeyError(name)
        s = self._read(); s["history"].append(name); s["active"] = name; self._write(s); return name

    def rollback(self):
        s = self._read()
        if len(s["history"]) < 2: raise RuntimeError("nothing to roll back to")
        s["history"].pop(); s["active"] = s["history"][-1]; self._write(s); return s["active"]

    def promote_with_gate(self, candidate, gate_fn):
        """Promote, run the gate on the candidate; auto-rollback if it fails. Returns (ok, report)."""
        self.promote(candidate)
        ok, report = gate_fn(REGISTRY[candidate])
        if not ok:
            self.rollback()
        return ok, report
