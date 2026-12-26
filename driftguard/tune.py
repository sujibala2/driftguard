"""Leave-one-incident-out tuning of the signal weights.

For each incident, the weights are tuned on all the OTHER incidents and the clean releases of the other
packages, then tested on the held-out incident and on the clean releases of its own package. Every release is
therefore scored with weights that never saw it. Tier thresholds stay fixed (alert at 40)."""
import argparse, random
from collections import Counter, defaultdict
from . import evaluate as ev
from .engine import MIN_HISTORY, WEIGHTS, evaluate

KEYS = list(WEIGHTS)
THRESHOLD = 40
LAMBDA = 20.0          # objective = incident-level recall - LAMBDA * false-positive rate (set with --lam)
STEP, MAXW = 5, 60

def mask_of(signals):
    return sum(1 << KEYS.index(k) for k in signals)

def collect():
    data, tags = ev.load()
    incs = ev.load_incidents()
    bad = ev.bad_versions(incs)
    pk = [p for p in data if len(data[p]["rows"]) <= ev.MAX_VERSIONS]
    clean = []                                            # (package, mask)
    for p in pk:
        h = ev.releases(p, data, tags, exclude=bad.get(p, ()))
        for i in range(MIN_HISTORY, len(h)):
            clean.append((p, mask_of(s[0] for s in evaluate(h, i).signals)))
    inc = []                                              # (incident id, package, mask)
    for it in incs:
        for label, cat, hist, real in ev.incident_releases(data, tags, [it]):
            if hist is not None:
                inc.append((it["id"], it["package"], mask_of(s[0] for s in evaluate(hist, len(hist) - 1).signals)))
    return clean, inc

def assign_folds(clean, inc):
    ids = sorted({i[0] for i in inc})
    fold_of_pkg = {pkg: ids.index(iid) for iid, pkg, _ in inc}
    others = sorted({p for p, _ in clean if p not in fold_of_pkg})
    for n, p in enumerate(others):
        fold_of_pkg[p] = n % len(ids)                      # packages without an incident are spread over the folds
    return ids, fold_of_pkg

def score(w, mask):
    return sum(w[k] for j, k in enumerate(KEYS) if mask >> j & 1)

def objective(w, clean_c, inc_c, n_inc):
    tp = sum(c for m, c in inc_c.items() if score(w, m) >= THRESHOLD)
    fp = sum(c for m, c in clean_c.items() if score(w, m) >= THRESHOLD)
    return tp / n_inc - LAMBDA * fp / max(1, sum(clean_c.values()))

def tune(clean_c, inc_c, n_inc, restarts, seed):
    rnd = random.Random(seed)
    best, best_j = dict(WEIGHTS), None
    for r in range(restarts):
        w = dict(WEIGHTS) if r == 0 else {k: max(0, min(MAXW, WEIGHTS[k] + rnd.choice((-10, -5, 0, 5, 10)))) for k in KEYS}
        j = objective(w, clean_c, inc_c, n_inc)
        improved = True
        while improved:
            improved = False
            for k in KEYS:
                for d in (-2 * STEP, -STEP, STEP, 2 * STEP):
                    v = max(0, min(MAXW, w[k] + d))
                    if v == w[k]:
                        continue
                    w2 = dict(w); w2[k] = v
                    j2 = objective(w2, clean_c, inc_c, n_inc)
                    if j2 > j + 1e-12:
                        w, j, improved = w2, j2, True
        dist = sum(abs(w[k] - WEIGHTS[k]) for k in KEYS)
        if best_j is None or j > best_j[0] + 1e-12 or (abs(j - best_j[0]) <= 1e-12 and dist < best_j[1]):
            best, best_j = w, (j, dist)
    return best

def sensitivity(clean, inc, ids, a, samples=3000):
    """How much do the results move when every weight is changed by up to +-10 (in steps of 5)?"""
    rnd = random.Random(a.seed)
    masks = defaultdict(list)
    for iid, _, m in inc:
        masks[iid].append(m)
    cm = Counter(m for _, m in clean)
    rows = []
    for _ in range(samples):
        w = {k: max(0, min(MAXW, WEIGHTS[k] + rnd.choice((-10, -5, 0, 5, 10)))) for k in KEYS}
        rel = sum(1 for ms in masks.values() for m in ms if score(w, m) >= THRESHOLD)
        got = sum(1 for ms in masks.values() if any(score(w, m) >= THRESHOLD for m in ms))
        fp = sum(c for m, c in cm.items() if score(w, m) >= THRESHOLD)
        rows.append((rel / len(inc), got / len(masks), fp / len(clean)))
    def pct(vals, q):
        v = sorted(vals); return v[int(q * (len(v) - 1))]
    print(f"Mode: {'stable only' if a.stable_only else 'all releases'} | {samples} random weight vectors, each weight changed by up to +-10")
    for i, name in enumerate(("release recall", "incident recall", "false-positive rate")):
        col = [r[i] for r in rows]
        print(f"  {name:<20} 5th pct {100*pct(col,.05):5.1f}% | median {100*pct(col,.5):5.1f}% | 95th pct {100*pct(col,.95):5.1f}%")
    ok = sum(1 for r in rows if r[0] >= 0.70 and r[2] <= 0.01)
    print(f"  share of vectors with release recall >= 70% and false alarms <= 1%: {100*ok/len(rows):.0f}%")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stable-only", action="store_true")
    ap.add_argument("--restarts", type=int, default=12)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--lam", type=float, default=20.0, help="penalty on the false-positive rate in the tuning objective")
    ap.add_argument("--sensitivity", action="store_true", help="instead of tuning, perturb the hand-set weights and report the spread")
    ap.add_argument("--quiet", action="store_true", help="print only the held-out summary lines")
    a = ap.parse_args()
    global LAMBDA
    LAMBDA = a.lam
    ev.STABLE_ONLY = a.stable_only
    clean, inc = collect()
    ids, fold_of = assign_folds(clean, inc)
    per_inc = Counter(i[0] for i in inc)
    # global counters; incident releases weighted so every incident counts once
    g_clean, g_inc = Counter(m for _, m in clean), defaultdict(float)
    f_clean, f_inc = defaultdict(Counter), defaultdict(lambda: defaultdict(float))
    for p, m in clean:
        f_clean[fold_of[p]][m] += 1
    for iid, p, m in inc:
        g_inc[m] += 1 / per_inc[iid]; f_inc[ids.index(iid)][m] += 1 / per_inc[iid]
    n = len(ids)
    if a.sensitivity:
        sensitivity(clean, inc, ids, a)
        return
    print(f"Mode: {'stable only' if a.stable_only else 'all releases'} | incidents scored: {n} | clean releases: {len(clean)} | restarts: {a.restarts}\n")
    hand = dict(WEIGHTS)
    res = {"hand": {"tp": 0, "fp": 0, "det": {}}, "tuned": {"tp": 0, "fp": 0, "det": {}}}
    weights_by_fold = []
    for k, iid in enumerate(ids):
        tr_clean = Counter(g_clean); tr_clean.subtract(f_clean[k])
        tr_inc = defaultdict(float, g_inc)
        for m, c in f_inc[k].items():
            tr_inc[m] -= c
        w = tune({m: c for m, c in tr_clean.items() if c > 0}, {m: c for m, c in tr_inc.items() if c > 1e-9}, n - 1, a.restarts, a.seed + k)
        weights_by_fold.append(w)
        for name, ww in (("hand", hand), ("tuned", w)):
            hit = [score(ww, m) >= THRESHOLD for i2, p2, m in inc if i2 == iid]
            res[name]["det"][iid] = (sum(hit), len(hit))
            res[name]["tp"] += sum(hit)
            res[name]["fp"] += sum(c for m, c in f_clean[k].items() if score(ww, m) >= THRESHOLD)
        if not a.quiet: print(f"  held out {iid:<28} hand {res['hand']['det'][iid][0]}/{res['hand']['det'][iid][1]}   tuned {res['tuned']['det'][iid][0]}/{res['tuned']['det'][iid][1]}")
    N, M = len(clean), len(inc)
    print("\nHeld-out results (every release scored with weights that never saw it):")
    for name, label in (("hand", "hand-set weights"), ("tuned", "tuned weights (leave-one-incident-out)")):
        r = res[name]
        got = sum(1 for d in r["det"].values() if d[0] > 0)
        print(f"  {label:<42} releases {r['tp']}/{M} ({100*r['tp']/M:.1f}%) | incidents {got}/{n} | false alarms {r['fp']} ({100*r['fp']/N:.2f}%)")
    if a.quiet:
        return
    print("\nWeights chosen in each fold (min / mean / max) versus the hand-set value:")
    for k in KEYS:
        vals = [w[k] for w in weights_by_fold]
        print(f"  {k:<22} hand {WEIGHTS[k]:>2} | tuned min {min(vals):>2} mean {sum(vals)/len(vals):>5.1f} max {max(vals):>2}")
    full = tune(dict(g_clean), {m: c for m, c in g_inc.items() if c > 1e-9}, n, a.restarts, a.seed + 99)
    print("\nWeights tuned on ALL incidents (in-sample, for reference only; do not report as a result):")
    print("  " + ", ".join(f"{k}={full[k]}" for k in KEYS))

if __name__ == "__main__":
    main()