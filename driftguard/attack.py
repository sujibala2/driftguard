"""Launch an attack against the running interactive live simulation (see driftguard.livedemo).

  python -m driftguard.attack normal         a genuine release (axios 1.15.0)       -> should stay quiet
  python -m driftguard.attack hijack         replay of the March 2026 axios hijack  -> Tier 2
  python -m driftguard.attack installscript  Shai-Hulud style install script        -> Tier 2
  python -m driftguard.attack stealth        replay of the debug hijack             -> Tier 1 (a known miss)
  python -m driftguard.attack worst          invented worst case                    -> Tier 3 and a rollback patch
  python -m driftguard.attack custom --package axios --version 3.0.0 --publisher mallory --install-script --dep evil-pkg
"""
import argparse, json, sys
from datetime import datetime, timedelta, timezone
import requests
from .livedemo import PORT
from .simulate import SNAP

def previous(data, pkg, cut):
    return [r for r in data[pkg]["rows"] if r["t"] < cut][-1]

def preset(name, data):
    if name == "normal":
        return "axios", next(r for r in data["axios"]["rows"] if r["v"] == "1.15.0"), True
    if name == "hijack":
        p = previous(data, "axios", "2026-03-31T00:21")
        return "axios", dict(v="1.14.1", t=data["axios"]["time"]["1.14.1"], pub="jasonsaayman", inst=0, prov=0,
                             deps=p["deps"] + ["plain-crypto-js"]), False
    if name == "installscript":
        p = previous(data, "@ctrl/tinycolor", "2025-09-15T19:52")
        return "@ctrl/tinycolor", dict(v="4.1.1", t=data["@ctrl/tinycolor"]["time"]["4.1.1"], pub=p["pub"], inst=1, prov=0,
                                       deps=p["deps"]), False
    if name == "stealth":
        p = previous(data, "debug", "2025-09-08T13:12")
        return "debug", dict(v="4.4.2", t=data["debug"]["time"]["4.4.2"], pub=p["pub"], inst=0, prov=0, deps=p["deps"]), False
    if name == "worst":
        base = next(r for r in data["axios"]["rows"] if r["v"] == "1.15.0")
        return "axios", dict(v="9.9.3", t="2026-04-20T03:12:00.000Z", pub="new-account", inst=1, prov=0,
                             deps=base["deps"] + ["evil-a", "evil-b"]), False
    raise SystemExit(f"unknown scenario: {name}")

def custom(a, base):
    pack = requests.get(f"{base}/{a.package.replace('/', '%2f')}", timeout=10).json()
    if not pack.get("versions"):
        raise SystemExit(f"{a.package} is not part of this demo")
    last_v = max(pack["time"], key=lambda v: pack["time"][v])
    last = pack["versions"][last_v]
    last_t = datetime.fromisoformat(pack["time"][last_v].replace("Z", "+00:00"))
    when = (last_t + timedelta(days=1)).replace(hour=a.hour, minute=7, second=0, microsecond=0, tzinfo=timezone.utc)
    deps = sorted(set((last.get("dependencies") or {}).keys()) | set(a.dep or []))
    rel = dict(v=a.version, t=when.isoformat().replace("+00:00", "Z"), pub=a.publisher or last["_npmUser"]["name"],
               inst=int(a.install_script), prov=int(a.provenance), deps=deps)
    return a.package, rel, a.tagged

def main():
    ap = argparse.ArgumentParser(description="Launch an attack against the running live simulation")
    ap.add_argument("scenario", choices=["normal", "hijack", "installscript", "stealth", "worst", "custom"])
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--package", default="axios", help="custom: axios, debug or @ctrl/tinycolor")
    ap.add_argument("--version", default="9.9.9")
    ap.add_argument("--publisher", help="custom: account that publishes (default: the usual publisher)")
    ap.add_argument("--install-script", action="store_true", help="custom: the release adds an install script")
    ap.add_argument("--dep", action="append", help="custom: add a new dependency (repeatable)")
    ap.add_argument("--hour", type=int, default=3, help="custom: UTC hour of publication")
    ap.add_argument("--provenance", action="store_true", help="custom: the release carries build provenance")
    ap.add_argument("--tagged", action="store_true", help="custom: a matching Git tag exists")
    a = ap.parse_args()
    base = f"http://127.0.0.1:{a.port}"
    try:
        if a.scenario == "custom":
            pkg, rel, tagged = custom(a, base)
        else:
            data = json.loads((SNAP / "data.json").read_text(encoding="utf-8"))
            pkg, rel, tagged = preset(a.scenario, data)
        r = requests.post(f"{base}/_publish", json={"package": pkg, "release": rel, "tagged": tagged}, timeout=10)
    except requests.exceptions.ConnectionError:
        raise SystemExit("The live demo is not running. Start it first in another terminal:  python -m driftguard.livedemo")
    msg = r.json()
    if r.status_code == 200:
        print(f"Published {pkg}@{rel['v']} to the mock registry (publisher {rel['pub']}). Watch the other terminal.")
    else:
        print(f"Not published: {msg.get('error')}")

if __name__ == "__main__":
    main()