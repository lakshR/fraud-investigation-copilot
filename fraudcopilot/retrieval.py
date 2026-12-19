"""Two SEPARATE retrieval indexes (policy clauses vs. prior-case precedents). Pure-python TF-IDF stand-in
for an embedding index; swap `Index` for a vector store without touching callers."""
import math, re
from collections import Counter
STOP = set("a an the of to in at on and or is are was be it for with by as this that from not no".split())

def tok(t):
    return [w for w in re.findall(r"[a-z0-9]+", (t or "").lower()) if w not in STOP and len(w) > 1]

def stem(w):
    for suf in ("ing", "ed", "es", "s"):
        if w.endswith(suf) and len(w) > len(suf) + 3:
            return w[: -len(suf)]
    return w

def terms(t):
    return [stem(w) for w in tok(t)]

class Index:
    def __init__(self, docs, text_key="text", extra_key=None):
        self.docs, self.text_key, self.extra_key = list(docs), text_key, extra_key
        self._build()

    def add(self, doc):
        self.docs.append(doc); self._build()

    def _build(self):
        docs, text_key, extra_key = self.docs, self.text_key, self.extra_key
        self.vecs, df = [], Counter()
        toks = [terms((d.get(extra_key, "") + " " if extra_key else "") + d[text_key]) for d in docs]
        for t in toks:
            df.update(set(t))
        n = len(docs)
        self.idf = {w: math.log((1 + n) / (1 + c)) + 1 for w, c in df.items()}
        for t in toks:
            self.vecs.append(self._vec(t))

    def _vec(self, t):
        c = Counter(t)
        v = {w: (1 + math.log(f)) * self.idf.get(w, 0) for w, f in c.items()}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        return {w: x / norm for w, x in v.items()}

    def search(self, query, k=2, min_score=0.25):
        q = self._vec(terms(query))
        scored = [(sum(q.get(w, 0) * x for w, x in v.items()), d) for v, d in zip(self.vecs, self.docs)]
        scored.sort(key=lambda s: -s[0])
        # precision over recall: hard cutoff, a missed precedent is recoverable, a wrong one is not
        return [(round(s, 3), d) for s, d in scored[:k] if s >= min_score]
