"""Stronger baselines: every signal used alone, 'any signal fires', and a score-threshold sweep of the full system."""
from . import evaluate as ev
from .engine import MIN_HISTORY, NAMES, WEIGHTS, evaluate

def collect():
    data, tags = ev.load()
    inc_specs = ev.load_incidents()
    bad = ev.bad_versions(inc_specs)
    pk = [p for p in data if len(data[p]["rows"]) <= ev.MAX_VERSIONS]
    clean = []                                   # (signal keys, score, publisher_only_flag) per clean release
    for p in pk:
        h = ev.releases(p, data, tags, exclude=bad.get(p, ()))
        for i in range(MIN_HISTORY, len(h)):
            r = evaluate(h, i)
            clean.append(({s[0] for s in r.signals}, r.score, ev.publisher_only_flag(h, i)))
    inc = []
    for label, cat, hist, real in ev.incident_releases(data, tags, inc_specs):
        if hist is None:
            continue
        r = evaluate(hist, len(hist) - 1)
        inc.append((label, {s[0] for s in r.signals}, r.score, ev.publisher_only_flag(hist, len(hist) - 1)))
    return clean, inc

def row(name, det_c, det_i, n, m):
    tp = sum(det_i); fp = sum(det_c)
    prec = tp / (tp + fp) if tp + fp else 0
    return f"  {name:<38} recall {tp}/{m} ({100*tp/m:>5.1f}%)  false alarms {fp:>5} ({100*fp/n:>5.2f}%)  precision {100*prec:>5.1f}%"

def main():
    import sys
    ev.STABLE_ONLY = "--stable-only" in sys.argv
    clean, inc = collect()
    n, m = len(clean), len(inc)
    print(f"Mode: {'stable only' if ev.STABLE_ONLY else 'all releases'} | clean releases: {n} | incident releases: {m}\n")
    print("Detector (alert when ...)")
    print(row("publisher-only rule", [c[2] for c in clean], [i[3] for i in inc], n, m))
    for k in WEIGHTS:
        print(row(f"signal alone: {NAMES[k]}", [k in c[0] for c in clean], [k in i[1] for i in inc], n, m))
    print(row("any signal fires (score > 0)", [c[1] > 0 for c in clean], [i[2] > 0 for i in inc], n, m))
    print("\nFull DriftGuard score, alert threshold sweep:")
    for t in (10, 20, 30, 40, 50, 60, 70):
        print(row(f"score >= {t}" + ("   <- Tier 2 (used)" if t == 40 else ""), [c[1] >= t for c in clean], [i[2] >= t for i in inc], n, m))

if __name__ == "__main__":
    main()