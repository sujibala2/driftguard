"""Live simulation: a local mock npm registry replays real incident releases while the watcher polls it.

The history of every package is real (collected from npm). The "attack" releases replay the documented
attributes of real incidents, plus one synthetic worst case. Everything is labelled SIMULATED."""
import argparse, json, shutil, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote
from . import alerts, registry, watch
from .engine import TIER_NAMES

ROOT = Path(__file__).resolve().parents[1]
SNAP = ROOT / "data" / "snapshot"

def build_pack(pkg, rows, repo):
    versions, times = {}, {}
    for r in rows:
        versions[r["v"]] = {"_npmUser": {"name": r["pub"]},
                            "scripts": {"postinstall": "node bundle.js"} if r["inst"] else {},
                            "dist": {"attestations": {"url": "x"}} if r["prov"] else {},
                            "dependencies": {d: "*" for d in r["deps"]}}
        times[r["v"]] = r["t"]
    return {"name": pkg, "versions": versions, "time": times, "repository": {"url": repo}}

class Mock:
    def __init__(self, data):
        self.data, self.packs, self.lock = data, {}, threading.Lock()
    def load(self, pkg, cut):
        rows = [r for r in self.data[pkg]["rows"] if r["t"] < cut]
        self.packs[pkg] = build_pack(pkg, rows, self.data[pkg]["repo"] or "")
    def publish(self, pkg, rel):
        with self.lock:
            p = self.packs[pkg]
            p["versions"][rel["v"]] = {"_npmUser": {"name": rel["pub"]},
                "scripts": {"postinstall": "node bundle.js"} if rel["inst"] else {},
                "dist": {"attestations": {"url": "x"}} if rel["prov"] else {},
                "dependencies": {d: "*" for d in rel["deps"]}}
            p["time"][rel["v"]] = rel["t"]
    def handler(self):
        mock = self
        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                name = unquote(self.path.lstrip("/"))
                with mock.lock:
                    pack = mock.packs.get(name)
                    body = json.dumps(pack).encode() if pack else b"{}"
                self.send_response(200 if pack else 404)
                self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(body)
            def log_message(self, *a): pass
        return H

def main():
    ap = argparse.ArgumentParser(description="DriftGuard live simulation")
    ap.add_argument("--speed", type=float, default=1.0, help="1.0 = about 50 s run, 2.0 = twice as fast")
    ap.add_argument("--out", default="out/sim")
    a = ap.parse_args()
    out = Path(a.out)
    if out.exists(): shutil.rmtree(out)
    (out / "demo-app").mkdir(parents=True)
    data = json.loads((SNAP / "data.json").read_text(encoding="utf-8"))
    tags = {p: set(t) for p, t in json.loads((SNAP / "tags.json").read_text(encoding="utf-8")).items()}
    # consumer project that already upgraded to the bad versions (this is what a rollback would fix)
    manifest = out / "demo-app" / "package.json"
    manifest.write_text(json.dumps({"name": "demo-app", "dependencies": {
        "axios": "9.9.3", "@ctrl/tinycolor": "4.1.1", "debug": "4.4.2"}}, indent=2) + "\n")
    mock = Mock(data)
    cuts = {"axios": "2026-03-31T00:21", "debug": "2025-09-08T13:12", "@ctrl/tinycolor": "2025-09-15T19:52"}
    for p, c in cuts.items(): mock.load(p, c)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), mock.handler())
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}"
    prev = {p: [r for r in data[p]["rows"] if r["t"] < cuts[p]][-1] for p in cuts}  # last release before the attack
    real = {r["v"]: r for r in data["axios"]["rows"]}
    ax_deps = real["1.14.0"]["deps"]
    T = lambda p, v: data[p]["time"][v]
    scenario = [  # (seconds, package, label, release dict)
      (6,  "axios", "SIMULATED replay of the Mar 2026 axios hijack (documented attributes)",
           dict(v="1.14.1", t=T("axios", "1.14.1"), pub="jasonsaayman", inst=0, prov=0, deps=ax_deps + ["plain-crypto-js"])),
      (18, "axios", "REAL legitimate release 1.15.0 (should stay quiet)", real["1.15.0"]),
      (24, "@ctrl/tinycolor", "SIMULATED replay of a Shai-Hulud style release (postinstall hook)",
           dict(v="4.1.1", t=T("@ctrl/tinycolor", "4.1.1"), pub=prev["@ctrl/tinycolor"]["pub"], inst=1, prov=0,
                deps=prev["@ctrl/tinycolor"]["deps"])),
      (32, "debug", "SIMULATED replay of the Sep 2025 debug hijack (looks like normal habits)",
           dict(v="4.4.2", t=T("debug", "4.4.2"), pub=prev["debug"]["pub"], inst=0, prov=0,
                deps=prev["debug"]["deps"])),
      (40, "axios", "SYNTHETIC worst case (new account, install script, no provenance, odd hour)",
           dict(v="9.9.3", t="2026-04-20T03:12:00.000Z", pub="new-account", inst=1, prov=0, deps=real["1.15.0"]["deps"] + ["evil-a", "evil-b"])),
    ]
    scenario = [(s / a.speed, *rest) for s, *rest in scenario]
    GRACE = 8 / a.speed
    state, t0, results = {}, time.time(), []
    stamp = lambda: f"[{time.time() - t0:5.1f}s]"
    print("=" * 70 + "\nDriftGuard live simulation (mock registry; real histories; labelled attacks)\n" + "=" * 70)
    def tags_fn(pkg, pack):
        return set(tags.get(pkg, set()))
    announced = set()
    def on_event(ev, kind):
        if kind == "pending":
            if (ev["pkg"], ev["version"]) not in announced:
                announced.add((ev["pkg"], ev["version"]))
                print(f"{stamp()}   {ev['pkg']}@{ev['version']}: score {ev['score']} so far (Git tag check waits {GRACE:.0f}s grace)")
            return
        tag = {"alert": "ALERT", "final": "final"}[kind]
        print(f"{stamp()} --- {tag}: {ev['pkg']}@{ev['version']}  score {ev['score']}  {TIER_NAMES[ev['tier']]}")
        if ev["tier"] >= 1:
            print("\n".join("      " + l for l in ev["report"].splitlines()))
        res = alerts.emit(ev, str(out), True, None, None, str(manifest), 3, print)
        if ev["tier"] >= 2:
            print(f"      delivered -> {res.get('issue','')}" + (f" | rollback: {res['rollback']['status']}" if "rollback" in res else ""))
        results.append(ev)
    watch.run_once(list(cuts), base, state, time.time(), GRACE, tags_fn, on_event, lambda m: print(f"{stamp()} {m}"))
    queue = list(scenario)
    end = max(s for s, *_ in scenario) + GRACE + 4 / a.speed
    while time.time() - t0 < end:
        while queue and time.time() - t0 >= queue[0][0]:
            _, pkg, label, rel = queue.pop(0)
            print(f"\n{stamp()} >>> {label}\n{stamp()}     registry now lists {pkg}@{rel['v']}")
            mock.publish(pkg, rel)
        watch.run_once(list(cuts), base, state, time.time(), GRACE, tags_fn, on_event, lambda m: None)
        time.sleep(1.0 / a.speed)
    print("\n" + "=" * 70 + "\nSUMMARY (final tier per release)\n" + "=" * 70)
    final = {}
    for ev in results: final[(ev["pkg"], ev["version"])] = ev
    for (p, v), ev in final.items():
        print(f"  {p+'@'+v:<24} score {ev['score']:>3}  {TIER_NAMES[ev['tier']]}")
    print(f"\nFiles written to {out}/ : alerts.log, issues/*.md, rollback/*.patch")
    srv.shutdown()

if __name__ == "__main__":
    main()