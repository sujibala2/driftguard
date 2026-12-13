"""Evaluation: false positives on clean releases, detection of rebuilt incident releases, signal ablation."""
import json
from collections import Counter
from pathlib import Path
from . import registry
from .engine import MIN_HISTORY, WEIGHTS, Release, evaluate

DATA = Path(__file__).resolve().parents[1] / "data" / "eval"
MAX_VERSIONS = 1000          # packages with more versions are mostly automated canary builds

# (label, package, version, publisher, has install script, new dependency names)
INCIDENTS = [
    ("axios 1.14.1", "axios", "1.14.1", "jasonsaayman", 0, ["plain-crypto-js"]),
    ("axios 0.30.4", "axios", "0.30.4", "jasonsaayman", 0, ["plain-crypto-js"]),
    ("chalk 5.6.1", "chalk", "5.6.1", "qix", 0, []),
    ("debug 4.4.2", "debug", "4.4.2", "qix", 0, []),
    ("tinycolor 4.1.1", "@ctrl/tinycolor", "4.1.1", "scttcper", 1, []),
    ("tinycolor 4.1.2", "@ctrl/tinycolor", "4.1.2", "scttcper", 1, []),
]

def load():
    data = json.loads((DATA / "data.json").read_text(encoding="utf-8"))
    tags = {p: set(t) for p, t in json.loads((DATA / "tags.json").read_text(encoding="utf-8")).items()}
    return data, tags

def releases(pkg, data, tags):
    rows = sorted(data[pkg]["rows"], key=lambda r: r["t"])
    return [Release(r["v"], r["t"], r["pub"], r["inst"], r["prov"], r["deps"],
                    registry.has_tag(tags.get(pkg, set()), pkg, r["v"])) for r in rows]

def publisher_only_flag(hist, i):
    r, h, seen = hist[i], hist[max(0, i - 20):i], {x.pub for x in hist[:i]}
    usual = Counter(x.pub for x in h).most_common(1)[0][0]
    return int(r.pub not in seen or r.pub != usual)

def incident_history(label, pkg, ver, pub, inst, newdeps, data, tags):
    rels = releases(pkg, data, tags)
    t = data[pkg]["time"][ver]
    hist = [r for r in rels if r.t < t]
    rel = Release(ver, t, pub, inst, 0, sorted(set(hist[-1].deps) | set(newdeps)),
                  registry.has_tag(tags.get(pkg, set()), pkg, ver))
    return hist + [rel]

def run(disabled=()):
    data, tags = load()
    pk = [p for p in data if len(data[p]["rows"]) <= MAX_VERSIONS]
    tiers, base, fps = Counter(), 0, []
    for p in pk:
        h = releases(p, data, tags)
        for i in range(MIN_HISTORY, len(h)):
            res = evaluate(h, i, disabled=disabled)
            tiers[res.tier] += 1
            base += publisher_only_flag(h, i)
            if res.tier >= 2:
                fps.append((p, h[i].v, h[i].t[:4], res.score))
    inc = []
    for lab, p, v, pub, inst, nd in INCIDENTS:
        h = incident_history(lab, p, v, pub, inst, nd, data, tags)
        res = evaluate(h, len(h) - 1, disabled=disabled)
        inc.append((lab, res.score, res.tier, [s[0] for s in res.signals], publisher_only_flag(h, len(h) - 1)))
    return pk, data, tiers, base, fps, inc

def main():
    pk, data, tiers, base, fps, inc = run()
    n = sum(tiers.values())
    alerts = tiers[2] + tiers[3]
    print(f"Packages evaluated: {len(pk)}  (excluded >{MAX_VERSIONS} versions: {[p for p in data if p not in pk]})")
    print(f"Scored clean releases: {n}")
    print(f"Tiers  clean {tiers[0]} ({100*tiers[0]/n:.1f}%) | Tier 1 {tiers[1]} ({100*tiers[1]/n:.1f}%) | "
          f"Tier 2 {tiers[2]} ({100*tiers[2]/n:.2f}%) | Tier 3 {tiers[3]}")
    print(f"Alerts (Tier 2+): {alerts} = {1000*alerts/n:.1f} per 1,000 releases")
    print(f"Publisher-only baseline flags: {base} ({100*base/n:.1f}%) = {1000*base/n:.1f} per 1,000")
    print(f"Alert reduction vs baseline: {100*(1-alerts/base):.1f}%   | packages with an alert: {len({f[0] for f in fps})} of {len(pk)}")
    print("\nIncident releases (rebuilt from documented attributes):")
    for lab, s, t, sig, b in inc:
        print(f"  {lab:<16} score {s:>3}  Tier {t}  baseline_flag={b}  signals={sig}")
    tp = sum(1 for x in inc if x[2] >= 2)
    fn, fp = len(inc) - tp, alerts
    print(f"\nTP {tp}  FN {fn}  FP {fp}  TN {n - fp}")
    print(f"Recall {tp/len(inc):.3f} | Precision {tp/(tp+fp):.3f} | FPR {fp/n:.4f} | baseline recall {sum(x[4] for x in inc)/len(inc):.3f}")
    print("\nAblation (signal removed -> incidents alerted of %d, clean alerts):" % len(inc))
    print(f"  {'none (full system)':<22} {tp}  {alerts}")
    for k in WEIGHTS:
        _, _, t2, _, _, i2 = run((k,))
        print(f"  {k:<22} {sum(1 for x in i2 if x[2] >= 2)}  {t2[2] + t2[3]}")
    pre = sum(1 for f in fps if "-" in f[1])
    old = sum(1 for f in fps if int(f[2]) <= 2016)
    print(f"\nFalse positives: {len(fps)} | pre-release versions: {pre} | published in 2016 or earlier: {old}")
    for f in fps:
        print("  ", f)

if __name__ == "__main__":
    main()