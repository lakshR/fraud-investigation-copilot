import sys, pathlib, os
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

def mode_from_argv():
    """live (real Claude models, needs ANTHROPIC_API_KEY) is the default; --sim = deterministic offline simulation."""
    if "--sim" in sys.argv: return "sim"
    if not (os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")):
        sys.exit("No credential: set ANTHROPIC_API_KEY (or ANTHROPIC_AUTH_TOKEN + ANTHROPIC_BASE_URL for a proxy/OpenRouter) for live mode, or pass --sim.")
    return "live"

def pmap(fn, items, workers=8):
    with ThreadPoolExecutor(max_workers=workers) as ex:
        return list(ex.map(fn, items))
