"""Evaluation on clean release histories and on a source-cited incident dataset (data/eval/incidents.json)."""
import argparse, json
from collections import Counter
from pathlib import Path
from . import registry
from .engine import MIN_HISTORY, WEIGHTS, Release, evaluate

DATA = Path(__file__).resolve().parents[1] / "data" / "eval"
MAX_VERSIONS = 1000          # packages with more versions are mostly automated canary builds
STABLE_ONLY = False          # set by --stable-only: ignore pre-release versions (those containing '-')

def load():
    data = json.loads((DATA / "data.json").read_text(encoding="utf-8"))
    tags = {p: set(t) for p, t in json.loads((DATA / "tags.json").read_text(encoding="utf-8")).items()}
    return data, tags

def load_incidents():
    return json.loads((DATA / "incidents.json").read_text(encoding="utf-8"))

def bad_versions(incidents):
    out = {}
    for i in incidents:
        out.setdefault(i["package"], set()).update(i["versions"])
    return out

def releases(pkg, data, tags, exclude=()):
    rows = sorted(data[pkg]["rows"], key=lambda r: r["t"])
    return [Release(r["v"], r["t"], r["pub"], r["inst"], r["prov"], r["deps"],
                    registry.has_tag(tags.get(pkg, set()), pkg, r["v"]))
            for r in rows if r["v"] not in exclude and not (STABLE_ONLY and "-" in r["v"])]

def publisher_only_flag(hist, i):
    r, h, seen = hist[i], hist[max(0, i - 20):i], {x.pub for x in hist[:i]}
    usual = Counter(x.pub for x in h).most_common(1)[0][0]
    return int(r.pub not in seen or r.pub != usual)

def incident_releases(data, tags, incidents):
    """One entry per malicious release: (label, category, history ending with that release, real_metadata)."""
    bad, out = bad_versions(incidents), []
    for inc in incidents:
        pkg = inc["package"]
        if pkg not in data:
            continue
        for ver in inc["versions"]:
            t = data[pkg]["time"].get(ver)
            if not t:
                continue
            hist = [r for r in releases(pkg, data, tags, exclude=bad[pkg]) if r.t < t]
            if len(hist) < MIN_HISTORY:
                out.append((f"{pkg}@{ver}", inc["category"], None, False)); continue
            real = next((r for r in data[pkg]["rows"] if r["v"] == ver), None)
            if real:                                           # the version still exists: use its real metadata
                rel = Release(ver, t, real["pub"], real["inst"], real["prov"], real["deps"], registry.has_tag(tags.get(pkg, set()), pkg, ver))
            else:                                              # rebuilt from documented attributes
                last = hist[-1]
                rel = Release(ver, t, inc["publisher"] or last.pub, inc["install_script"], inc["provenance"],
                              sorted(set(last.deps) | set(inc["new_dependencies"])), registry.has_tag(tags.get(pkg, set()), pkg, ver))
            out.append((f"{pkg}@{ver}", inc["category"], hist + [rel], bool(real)))
    return out

def run(disabled=(), data=None, tags=None, incidents=None):
    if data is None:
        data, tags = load()
    incidents = incidents if incidents is not None else load_incidents()
    bad = bad_versions(incidents)
    pk = [p for p in data if len(data[p]["rows"]) <= MAX_VERSIONS]
    tiers, base, fps = Counter(), 0, []
    for p in pk:
        h = releases(p, data, tags, exclude=bad.get(p, ()))
        for i in range(MIN_HISTORY, len(h)):
            res = evaluate(h, i, disabled=disabled)
            tiers[res.tier] += 1
            base += publisher_only_flag(h, i)
            if res.tier >= 2:
                fps.append((p, h[i].v, h[i].t[:4], res.score))
    inc = []
    for label, cat, hist, real in incident_releases(data, tags, incidents):
        if hist is None:
            inc.append((label, cat, None, None, None, None)); continue
        r = evaluate(hist, len(hist) - 1, disabled=disabled)
        inc.append((label, cat, r.score, r.tier, [s[0] for s in r.signals], publisher_only_flag(hist, len(hist) - 1)))
    return pk, data, tiers, base, fps, inc

def main():
    global STABLE_ONLY
    ap = argparse.ArgumentParser()
    ap.add_argument("--stable-only", action="store_true", help="ignore pre-release versions everywhere")
    a = ap.parse_args()
    STABLE_ONLY = a.stable_only
    pk, data, tiers, base, fps, inc = run()
    n = sum(tiers.values())
    alerts = tiers[2] + tiers[3]
    scored = [x for x in inc if x[2] is not None]
    print(f"Mode: {'stable releases only' if STABLE_ONLY else 'all releases'}")
    print(f"Packages in clean set: {len(pk)}  (excluded >{MAX_VERSIONS} versions: {[p for p in data if p not in pk]})")
    print(f"Scored clean releases: {n}")
    print(f"Tiers  clean {tiers[0]} ({100*tiers[0]/n:.1f}%) | Tier 1 {tiers[1]} ({100*tiers[1]/n:.1f}%) | Tier 2 {tiers[2]} ({100*tiers[2]/n:.2f}%) | Tier 3 {tiers[3]}")
    print(f"Alerts (Tier 2+): {alerts} = {1000*alerts/n:.1f} per 1,000 | publisher-only rule flags {base} ({100*base/n:.1f}%)")
    print(f"\nIncident releases scored: {len(scored)} of {len(inc)} (others lack enough history)")
    for lab, cat, s, t, sig, b in inc:
        print(f"  {lab:<26} {cat:<20} " + ("not scored" if s is None else f"score {s:>3} Tier {t} publisher_only={b} {sig}"))
    tp = sum(1 for x in scored if x[3] >= 2)
    print(f"\nRecall {tp}/{len(scored)} = {tp/len(scored):.3f} | FP {alerts} | Precision {tp/(tp+alerts):.3f} | FPR {alerts/n:.4f} | publisher-only recall {sum(x[5] for x in scored)}/{len(scored)}")
    for cat in sorted({x[1] for x in scored}):
        g = [x for x in scored if x[1] == cat]
        print(f"   {cat:<20} {sum(1 for x in g if x[3] >= 2)}/{len(g)} detected")
    print("\nAblation (signal removed -> incidents alerted, clean alerts):")
    print(f"  {'none (full system)':<22} {tp}/{len(scored)}  {alerts}")
    for k in WEIGHTS:
        _, _, t2, _, _, i2 = run((k,), data, load()[1])
        s2 = [x for x in i2 if x[2] is not None]
        print(f"  {k:<22} {sum(1 for x in s2 if x[3] >= 2)}/{len(s2)}  {t2[2] + t2[3]}")

if __name__ == "__main__":
    main()