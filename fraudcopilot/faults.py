"""Failure injection for live fallback demos."""
class Faults:
    def __init__(self):
        self.tools, self.models = {}, set()   # tool -> "error" | "hang"

    def tool_fault(self, tool): return self.tools.get(tool)
    def break_tool(self, tool, mode="hang"): self.tools[tool] = mode
    def break_model(self, name): self.models.add(name)
    def clear(self): self.tools.clear(); self.models.clear()
