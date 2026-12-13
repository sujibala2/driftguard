"""Build a self-contained HTML report from alerts.log files written by the watcher or the simulation."""
import argparse, html, json
from collections import Counter
from pathlib import Path

NAMES = {0: "clean", 1: "Tier 1", 2: "Tier 2", 3: "Tier 3"}
COL = {0: "#2e7d5b", 1: "#2f6fb5", 2: "#b7791f", 3: "#c0392b"}

def read(paths):
    ev = []
    for p in paths:
        f = Path(p)
        if f.exists():
            ev += [json.loads(l) for l in f.read_text(encoding="utf-8").splitlines() if l.strip()]
    last = {}
    for e in ev:                                   # keep the final result per release
        last[(e["pkg"], e["version"])] = e
    return list(last.values())

def build(events, patches_dir):
    e = html.escape
    c = Counter(x["tier"] for x in events)
    rows = "".join(
        f"<tr><td>{e(x['pkg'])}@{e(x['version'])}</td><td>{e(x['publisher'])}</td><td>{x['score']}</td>"
        f"<td><span class='b' style='background:{COL[x['tier']]}'>{NAMES[x['tier']]}</span></td>"
        f"<td>{e(', '.join(s[0] for s in x['signals']) or 'none')}</td></tr>" for x in sorted(events, key=lambda z: -z["score"]))
    cards = ""
    for x in sorted(events, key=lambda z: -z["score"]):
        if x["tier"] < 2:
            continue
        sig = "".join(f"<li><b>+{s[1]} {e(s[0])}</b>: {e(s[2])}</li>" for s in x["signals"])
        patch = Path(patches_dir) / ("%s-%s.patch" % (x["pkg"].replace("/", "_").replace("@", "_"), x["version"]))
        pre = f"<pre>{e(patch.read_text(encoding='utf-8'))}</pre>" if patch.exists() else ""
        cards += (f"<div class='card'><h3>{e(x['pkg'])}@{e(x['version'])} <span class='b' style='background:{COL[x['tier']]}'>"
                  f"{NAMES[x['tier']]}, score {x['score']}</span></h3><p>Published {e(x['published'])} by {e(x['publisher'])}</p>"
                  f"<ul>{sig}</ul><p><b>Action:</b> {e(x['action'])}</p><p><b>Last known-good version:</b> {e(str(x['last_known_good']))}</p>{pre}</div>")
    return f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>DriftGuard report</title><style>
:root{{--bg:#f6f7f9;--fg:#1c2330;--card:#fff;--line:#dde1e7;--mut:#667085}}
@media(prefers-color-scheme:dark){{:root{{--bg:#10151c;--fg:#e6e9ef;--card:#1a212b;--line:#2b3441;--mut:#9aa4b2}}}}
body{{font-family:Segoe UI,Arial,sans-serif;background:var(--bg);color:var(--fg);max-width:1050px;margin:auto;padding:24px}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px}}.card{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px;margin:12px 0}}
.stat{{font-size:28px;font-weight:700}}.b{{color:#fff;padding:2px 8px;border-radius:10px;font-size:12px}}.mut{{color:var(--mut)}}
table{{width:100%;border-collapse:collapse;background:var(--card);font-size:14px}}td,th{{border:1px solid var(--line);padding:6px 8px;text-align:left}}
pre{{background:var(--bg);padding:10px;overflow-x:auto;font-size:12px}}</style></head><body>
<h1>DriftGuard report</h1><p class="mut">Alerts and scored releases from the watcher or the live simulation. DriftGuard proposes; a human decides.</p>
<div class="grid"><div class="card"><div class="mut">Releases logged</div><div class="stat">{len(events)}</div></div>
<div class="card"><div class="mut">Clean / Tier 1</div><div class="stat">{c[0]} / {c[1]}</div></div>
<div class="card"><div class="mut">Tier 2 alerts</div><div class="stat">{c[2]}</div></div>
<div class="card"><div class="mut">Tier 3 proposals</div><div class="stat">{c[3]}</div></div></div>
<h2>All scored releases</h2><table><tr><th>Release</th><th>Publisher</th><th>Score</th><th>Tier</th><th>Signals</th></tr>{rows}</table>
<h2>Alerts (Tier 2 and above)</h2>{cards or "<p class='mut'>No alerts.</p>"}</body></html>"""

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--logs", nargs="+", default=["out/sim/alerts.log", "out/alerts.log"])
    ap.add_argument("--patches", default="out/sim/rollback")
    ap.add_argument("--out", default="out/report.html")
    a = ap.parse_args()
    ev = read(a.logs)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(build(ev, a.patches), encoding="utf-8")
    print(f"report written to {a.out} ({len(ev)} releases)")

if __name__ == "__main__":
    main()