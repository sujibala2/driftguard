"""Interactive live simulation.

Terminal 1:  python -m driftguard.livedemo        (a mock npm registry and the DriftGuard watcher, running live)
Terminal 2:  python -m driftguard.attack hijack   (publish an attack and watch terminal 1 react)

The package histories are real. The attack releases replay documented incidents (or whatever you type in)."""
import argparse, json, shutil, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote
from . import alerts, watch
from .engine import TIER_NAMES
from .simulate import Mock, SNAP

PORT = 8765
CUTS = {"axios": "2026-03-31T00:21", "debug": "2025-09-08T13:12", "@ctrl/tinycolor": "2025-09-15T19:52"}

def main():
    ap = argparse.ArgumentParser(description="DriftGuard interactive live simulation")
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--grace", type=float, default=8.0, help="seconds the Git tag check waits (a real deployment uses 1800)")
    ap.add_argument("--out", default="out/live")
    a = ap.parse_args()
    out = Path(a.out)
    if out.exists():
        shutil.rmtree(out)
    (out / "demo-app").mkdir(parents=True)
    manifest = out / "demo-app" / "package.json"
    manifest.write_text(json.dumps({"name": "demo-app", "dependencies": {
        "axios": "9.9.3", "@ctrl/tinycolor": "4.1.1", "debug": "4.4.2"}}, indent=2) + "\n")
    data = json.loads((SNAP / "data.json").read_text(encoding="utf-8"))
    tags = {p: set(t) for p, t in json.loads((SNAP / "tags.json").read_text(encoding="utf-8")).items()}
    mock = Mock(data)
    for p, c in CUTS.items():
        mock.load(p, c)

    class H(BaseHTTPRequestHandler):
        def _send(self, code, obj):
            body = json.dumps(obj).encode()
            self.send_response(code); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(body)
        def do_GET(self):
            name = unquote(self.path.lstrip("/"))
            with mock.lock:
                pack = mock.packs.get(name)
                body = json.loads(json.dumps(pack)) if pack else {}
            self._send(200 if pack else 404, body)
        def do_POST(self):
            if self.path != "/_publish":
                return self._send(404, {"error": "unknown path"})
            req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            pkg, rel = req["package"], req["release"]
            if pkg not in mock.packs:
                return self._send(404, {"error": f"{pkg} is not part of this demo"})
            if rel["v"] in mock.packs[pkg]["versions"]:
                return self._send(409, {"error": f"{pkg}@{rel['v']} is already published"})
            if req.get("tagged"):
                tags[pkg].add("v" + rel["v"])
            mock.publish(pkg, rel)
            self._send(200, {"ok": True})
        def log_message(self, *args):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", a.port), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{a.port}"
    stamp = lambda: time.strftime("[%H:%M:%S]")
    announced = set()
    def on_event(ev, kind):
        if kind == "pending":
            if (ev["pkg"], ev["version"]) not in announced:
                announced.add((ev["pkg"], ev["version"]))
                print(f"{stamp()}   {ev['pkg']}@{ev['version']}: score {ev['score']} so far (the Git tag check waits {a.grace:.0f}s)")
            return
        print(f"{stamp()} --- {'ALERT' if kind == 'alert' else 'final'}: {ev['pkg']}@{ev['version']}  score {ev['score']}  {TIER_NAMES[ev['tier']]}")
        print("\n".join("      " + l for l in ev["report"].splitlines()))
        if not watch.should_deliver(ev, kind):
            return
        res = alerts.emit(ev, str(out), True, None, None, str(manifest), 3, print)
        if ev["tier"] >= 2:
            extra = f" | rollback: {res['rollback']['status']}" if "rollback" in res else ""
            print(f"      delivered -> {res.get('issue', '')}{extra}")
    print("=" * 72)
    print("DriftGuard interactive live simulation")
    print(f"Mock npm registry on {base} with real histories of: {', '.join(CUTS)}")
    print("Open a SECOND terminal and launch an attack, for example:")
    print("   python -m driftguard.attack hijack")
    print("   python -m driftguard.attack custom --package axios --version 3.0.0 --publisher mallory --install-script --dep evil-pkg")
    print("Scenarios: normal, hijack, installscript, stealth, worst, custom.  Stop with Ctrl+C.")
    print("=" * 72)
    state = {}
    log = lambda m: print(f"{stamp()} {m}")
    try:
        while True:
            watch.run_once(list(CUTS), base, state, time.time(), a.grace, lambda pkg, pack: set(tags.get(pkg, set())), on_event, log)
            log = lambda m: None                       # only the first pass prints the "baseline learned" lines
            time.sleep(1)
    except KeyboardInterrupt:
        print(f"\nStopped. Alerts, issue files and rollback patches are in {out}\\")
        srv.shutdown()

if __name__ == "__main__":
    main()