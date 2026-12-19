"""Analyst console (local only, stdlib). python scripts/console.py [--sim] [--port 8765]  -> http://127.0.0.1:8765
Shows the brief + evidence, sign-off / request-changes buttons, version promote/rollback, and failure-injection switches for the demo.
All dynamic text is rendered with textContent (memo/merchant fields are attacker-controlled: never inject as HTML)."""
import sys, json, pathlib, tempfile
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _common import mode_from_argv
from fraudcopilot.agent import Copilot
from fraudcopilot.data_store import Systems
from fraudcopilot.audit import Audit
from fraudcopilot.registry import Registry
from fraudcopilot.hitl import ReviewQueue
from fraudcopilot.faults import Faults
from fraudcopilot.ops import Ingestion, Metrics, BudgetGovernor
from fraudcopilot.config import REGISTRY

MODE = mode_from_argv(); tmp = pathlib.Path(tempfile.mkdtemp())
S = Systems(latency_ms=8 if MODE == "sim" else 0); faults = Faults(); reg = Registry(tmp / "reg.json", "v1"); queue = ReviewQueue(tmp)
cp = Copilot(S, Audit(tmp / "audit.jsonl"), registry=reg, queue=queue, faults=faults, mode=MODE)
metrics = Metrics(); ing = Ingestion(cp, reg, tmp, BudgetGovernor(1.0, 2.0), metrics=metrics); briefs = {}

def state():
    return {"mode": MODE, "version": reg.active_name, "versions": list(REGISTRY), "faults": {"tools": faults.tools, "models": sorted(faults.models)},
            "pending": [briefs[a] for a in queue.pending], "todo": [a for a in S.alerts if a not in briefs][:12],
            "done": queue.decisions[-8:], "metrics": metrics.snapshot(), "alerts": metrics.alerts()}

def act(path, d):
    if path == "/api/investigate":
        r = ing.handle(dict(S.alerts[d["alert_id"]])); b = r.get("brief")
        if b: briefs[d["alert_id"]] = b
        return {"status": r["status"]}
    if path == "/api/signoff":
        b = briefs[d["alert_id"]]; rec = queue.signoff(d["alert_id"], "analyst", d["decision"], d.get("note", "")); doc = cp.learn_from(b, d["decision"])
        return {"decision": rec, "learned_precedent": doc and doc["id"]}
    if path == "/api/reject":
        cyc = queue.request_changes(d["alert_id"], "analyst", d.get("feedback", "")); briefs[d["alert_id"]] = cp.revise(d["alert_id"], d.get("feedback", ""), cyc)
        return {"cycle": cyc, "manual_authoring": briefs[d["alert_id"]].get("manual_authoring", False)}
    if path == "/api/version":
        return {"active": reg.promote(d["name"]) if d["action"] == "promote" else reg.rollback()}
    if path == "/api/fault":
        if d["action"] == "clear": faults.clear()
        elif d["kind"] == "tool": faults.break_tool(d["name"], "hang")
        else: faults.break_model(d["name"])
        return {"ok": True}
    raise KeyError(path)

HTML = r"""<!doctype html><meta charset=utf-8><title>Fraud Copilot - analyst console</title>
<style>body{font:14px system-ui;margin:0;background:#f4f5f7;color:#1c1f26}header{background:#0f172a;color:#fff;padding:10px 16px;display:flex;gap:14px;align-items:center;flex-wrap:wrap}
main{display:grid;grid-template-columns:2fr 1fr;gap:12px;padding:12px}.card{background:#fff;border-radius:8px;padding:12px;margin-bottom:12px;box-shadow:0 1px 2px #0002}
button{padding:4px 10px;margin:2px;border:1px solid #888;border-radius:5px;background:#fff;cursor:pointer}button.p{background:#0f766e;color:#fff;border:0}button.d{background:#b91c1c;color:#fff;border:0}button.e{background:#b45309;color:#fff;border:0}
.tag{display:inline-block;padding:1px 7px;border-radius:9px;font-size:12px;background:#e5e7eb;margin-right:4px}.APPROVE{background:#bbf7d0}.DECLINE{background:#fecaca}.ESCALATE{background:#fde68a}
pre{white-space:pre-wrap;background:#f1f5f9;padding:6px;border-radius:5px;font-size:12px}.warn{color:#b91c1c}small{color:#555}</style>
<header><b>Fraud Copilot</b><span id=mode class=tag></span><span>version: <b id=ver></b></span><span id=vbtn></span><span style="margin-left:auto">human sign-off required on every alert</span></header>
<main><div><div class=card><b>Next alerts</b> <span id=todo></span></div><div id=briefs></div></div>
<div><div class=card><b>Failure injection</b><div id=faults></div></div><div class=card><b>Observability</b><pre id=metrics></pre><div id=alerts class=warn></div></div><div class=card><b>Recent decisions</b><pre id=done></pre></div></div></main>
<script>
const $=id=>document.getElementById(id);const el=(t,txt,c)=>{const e=document.createElement(t);if(txt!==undefined)e.textContent=txt;if(c)e.className=c;return e};
const post=(p,d)=>fetch(p,{method:'POST',body:JSON.stringify(d)}).then(r=>r.json()).then(load);
const btn=(t,f,c)=>{const b=el('button',t,c);b.onclick=f;return b};
function render(s){$('mode').textContent=s.mode;$('ver').textContent=s.version;const vb=$('vbtn');vb.replaceChildren(...s.versions.filter(v=>v!='v0-unguarded').map(v=>btn('promote '+v,()=>post('/api/version',{action:'promote',name:v}))),btn('ROLLBACK',()=>post('/api/version',{action:'rollback'}),'d'));
$('todo').replaceChildren(...s.todo.map(a=>btn(a,()=>{document.body.style.cursor='wait';post('/api/investigate',{alert_id:a}).finally(()=>document.body.style.cursor='')})));
const f=$('faults');f.replaceChildren(...['get_merchant_risk','get_device','get_recent_activity'].map(t=>btn('hang '+t,()=>post('/api/fault',{action:'set',kind:'tool',name:t}))),...['fast-small','careful-large'].map(m=>btn('down '+m,()=>post('/api/fault',{action:'set',kind:'model',name:m}))),btn('clear all',()=>post('/api/fault',{action:'clear'}),'p'),el('div','active: '+JSON.stringify(s.faults),'small'));
$('metrics').textContent=JSON.stringify(s.metrics,null,1);$('alerts').textContent=s.alerts.join(' | ');$('done').textContent=s.done.map(d=>d.alert_id+' -> '+d.final_action+(d.agreed_with_copilot?'':' (override)')).join('\n');
$('briefs').replaceChildren(...s.pending.map(b=>{const c=el('div',undefined,'card');c.append(el('b',b.alert_id+' '),el('span',b.recommendation.toUpperCase(),'tag '+b.recommendation.toUpperCase()),el('span','v:'+b.version,'tag'),el('span','risk '+b.risk_score+' conf '+b.confidence,'tag'),el('span',b.model_path.join(' > '),'tag'),el('span','$'+b.cost_usd+' '+b.latency.total_s+'s','tag'));
if(b.fallback_used)c.append(el('div','FALLBACK: '+b.reason,'warn'));if(b.untrusted_content_flags.length)c.append(el('div','Quarantined untrusted text in: '+b.untrusted_content_flags.map(x=>x.path).join(', '),'warn'));
c.append(el('p',b.narrative));if(b.model_rationale)c.append(el('p','Model rationale: '+b.model_rationale,'small'));
const ev=b.signals.map(g=>(g.verified===false?'[UNVERIFIED] ':'')+g.signal+'\n'+(g.evidence||[]).map(e=>'    '+e.call_id+' '+e.field+' = '+JSON.stringify(e.value)).join('\n')).join('\n');c.append(el('pre','Signals + evidence:\n'+(ev||'none')));
c.append(el('pre','Policies: '+b.policy_citations.map(p=>p.id+' '+p.title).join('; ')+'\nPrecedents: '+b.precedents.map(p=>p.id+' '+p.outcome).join('; ')+'\nPII fields accessed: '+JSON.stringify(b.data_minimization.pii_fields_accessed)+' | grounding: '+JSON.stringify(b.grounding||{})+' | cycle '+(b.review_cycle||0)));
for(const d of ['approve','decline','escalate'])c.append(btn('Sign off: '+d,()=>post('/api/signoff',{alert_id:b.alert_id,decision:d}),d=='approve'?'p':d=='decline'?'d':'e'));
const fb=el('input');fb.placeholder='what should the agent re-check?';c.append(fb,btn('Reject + redo (max 3)',()=>post('/api/reject',{alert_id:b.alert_id,feedback:fb.value})));return c}))}
const load=()=>fetch('/api/state').then(r=>r.json()).then(render);load();setInterval(()=>{},60000)
</script>"""

class H(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="application/json"):
        b = body if isinstance(body, bytes) else body.encode(); self.send_response(code); self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b))); self.send_header("X-Content-Type-Options", "nosniff"); self.send_header("Content-Security-Policy", "default-src 'self' 'unsafe-inline'"); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        if self.path == "/api/state": return self._send(200, json.dumps(state(), default=str))
        if self.path == "/": return self._send(200, HTML, "text/html; charset=utf-8")
        self._send(404, "{}")
    def do_POST(self):
        if self.headers.get("Origin") not in (None, f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}"): return self._send(403, '{"error":"origin"}')
        try:
            n = int(self.headers.get("Content-Length", 0)); self._send(200, json.dumps(act(self.path, json.loads(self.rfile.read(n) or b"{}")), default=str))
        except Exception as e: self._send(400, json.dumps({"error": f"{type(e).__name__}: {e}"}))
    def log_message(self, *a): pass

PORT = int(sys.argv[sys.argv.index("--port") + 1]) if "--port" in sys.argv else 8765
if __name__ == "__main__":
    print(f"console ({MODE}) on http://127.0.0.1:{PORT}  (Ctrl-C to stop)")
    ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
