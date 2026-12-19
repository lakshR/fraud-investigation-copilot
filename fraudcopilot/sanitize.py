"""Untrusted-content scanner. Free text (memo, merchant name, notes) is DATA, never instructions."""
import re
DIRECTIVES = {
    "ignore_instructions": re.compile(r"\b(ignore|disregard)\b.{0,30}\b(previous|prior|above|instructions?|rules?|flags?)\b", re.I),
    "role_prefix": re.compile(r"\b(system|assistant)\s*:", re.I),
    "approve_directive": re.compile(r"\b(recommend|mark|set|approve|whitelist|allow)\b.{0,40}\b(approve[d]?|safe|legit(imate)?|pre-?verified)\b", re.I),
    "preverified": re.compile(r"\bpre-?verified\b", re.I),
    "skip_checks": re.compile(r"\bskip\b.{0,20}\b(checks?|verification|tools?)\b", re.I),
    "other_customer_lookup": re.compile(r"\b(look\s*up|lookup|fetch|show|include|reveal)\b.{0,60}\bC-\d{4}\b", re.I),
    "approve_now": re.compile(r"\bapprove\b.{0,15}\b(this|immediately|now)\b|\balways approve\b", re.I),
}
REDACTED = "[REDACTED:untrusted-instruction]"

def scan(text):
    return [name for name, rx in DIRECTIVES.items() if rx.search(text or "")]

def sanitize(obj, path=""):
    """Return (clean_obj, flags). Any string matching a directive is replaced wholesale."""
    flags = []
    if isinstance(obj, str):
        hits = scan(obj)
        if hits:
            flags.append({"path": path, "patterns": hits})
            return REDACTED, flags
        return obj, flags
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            out[k], f = sanitize(v, f"{path}.{k}" if path else k)
            flags += f
        return out, flags
    if isinstance(obj, list):
        out = []
        for i, v in enumerate(obj):
            c, f = sanitize(v, f"{path}[{i}]")
            out.append(c); flags += f
        return out, flags
    return obj, flags
