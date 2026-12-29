"""Watcher: poll the registry, score new releases, re-check pending ones after the tag grace period."""
import argparse, os, time
from pathlib import Path
from . import alerts, project, registry, store
from .engine import ACTIONS, MIN_HISTORY, NAMES, evaluate, explain, last_known_good

def should_deliver(ev, kind):
    """An alert is delivered once, when it is raised. A later 'final' result for a release that was already
    alerted (Tier 2 or higher) must not be delivered again, or issues, e-mails and rollback PRs would be duplicated."""
    return kind == "alert" or (kind == "final" and ev["tier"] < 2)

def process_package(pkg, base, state, now, grace_s, tags_fn, on_event, log=print):
    pack = registry.fetch_packument(pkg, base)
    ps = state.setdefault(pkg, {"seen": [], "first_seen": {}, "pending": [], "alerted": {}, "quarantine": []})
    versions = set(pack.get("versions", {}))
    if not ps["seen"]:                         # first run: learn the package silently
        ps["seen"] = sorted(versions)
        log(f"  {pkg}: baseline learned from {len(versions)} existing releases")
        return
    for v in sorted(versions - set(ps["seen"])):
        ps["seen"].append(v); ps["first_seen"][v] = now; ps["pending"].append(v)
        log(f"  NEW RELEASE {pkg}@{v}")
    if not ps["pending"]:
        return
    rel = registry.to_releases(pack, tags_fn(pkg, pack), pkg)
    for v in list(ps["pending"]):
        idx = next((i for i, r in enumerate(rel) if r.v == v), None)
        if idx is None:                        # removed from registry (as npm did for the real incidents)
            ps["pending"].remove(v); continue
        hist = [r for r in rel[:idx] if r.v not in ps["quarantine"]] + [rel[idx]]
        i = len(hist) - 1
        if i < MIN_HISTORY:
            ps["pending"].remove(v); log(f"  {pkg}@{v}: not enough history to score"); continue
        grace = (now - ps["first_seen"].get(v, now)) < grace_s
        res = evaluate(hist, i, grace_active=grace)
        lkg = last_known_good(hist, i)
        ev = {"pkg": pkg, "version": v, "published": hist[i].t, "publisher": hist[i].pub, "score": res.score,
              "tier": res.tier, "grace": grace, "last_known_good": lkg, "action": ACTIONS[res.tier],
              "signals": [(NAMES[k], w, why) for k, w, why in res.signals],
              "report": explain(pkg, hist, i, res, lkg, "  (tag check deferred: grace period)" if grace else "")}
        if res.tier > ps["alerted"].get(v, 0) and res.tier >= 2:
            on_event(ev, "alert")              # if delivery raises, the release stays pending and is retried
            ps["alerted"][v] = res.tier
            if v not in ps["quarantine"]:
                ps["quarantine"].append(v)     # flagged releases never pollute the baseline
        elif not grace:
            on_event(ev, "final")
        else:
            on_event(ev, "pending")
        if not grace:
            ps["pending"].remove(v)

def run_once(packages, base, state, now, grace_s, tags_fn, on_event, log=print):
    for p in packages:
        try:
            process_package(p, base, state, now, grace_s, tags_fn, on_event, log)
        except Exception as e:
            log(f"  {p}: skipped ({type(e).__name__}: {e})")

def default_tags(pkg, pack):
    return registry.git_tags(registry.repo_url(pack))

def load_packages(a):
    pkgs = []
    if a.project and not Path(a.project).exists():
        raise SystemExit(f"error: {a.project} not found. Run the command from your project folder or give the full path.")
    wl = Path(a.watchlist)
    if wl.exists():
        pkgs += [l.strip() for l in wl.read_text().splitlines() if l.strip() and not l.startswith("#")]
    if a.project:
        pkgs += sorted(project.direct_deps(Path(a.project).read_text(encoding="utf-8")))
    if a.lock and Path(a.lock).exists():
        pkgs += sorted(project.lock_names(Path(a.lock).read_text(encoding="utf-8")))
    seen, out = set(), []
    for p in pkgs:                                   # keep order: watchlist, direct dependencies, then transitive ones
        if p not in seen:
            seen.add(p); out.append(p)
    return out[:a.max_packages]

def main():
    ap = argparse.ArgumentParser(description="DriftGuard watcher")
    ap.add_argument("--watchlist", default="config/watchlist.txt")
    ap.add_argument("--project", help="package.json of the project to protect (its dependencies are watched)")
    ap.add_argument("--lock", help="package-lock.json (also watches transitive dependencies)")
    ap.add_argument("--max-packages", type=int, default=150)
    ap.add_argument("--state", default="state/state.json")
    ap.add_argument("--out", default="out")
    ap.add_argument("--grace", type=int, default=1800, help="seconds to wait before trusting a missing Git tag")
    ap.add_argument("--interval", type=int, default=0, help="poll every N seconds (0 = run once)")
    ap.add_argument("--manifest", help="package.json to patch for rollback pull requests (default: --project)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--once", action="store_true")
    a = ap.parse_args()
    pkgs = load_packages(a)
    manifest = a.manifest or a.project or "demo-app/package.json"
    token, repo = os.environ.get("GITHUB_TOKEN"), os.environ.get("GITHUB_REPOSITORY")
    dry = a.dry_run or not (token and repo)
    state = store.load(a.state)
    announced = set()
    def on_event(ev, kind):
        if kind == "pending":
            if (ev["pkg"], ev["version"]) not in announced:
                announced.add((ev["pkg"], ev["version"]))
                print(f"  {ev['pkg']}@{ev['version']}: score {ev['score']} so far, waiting for tag check")
            return
        print("\n" + ev["report"])
        if not should_deliver(ev, kind):
            return
        res = alerts.emit(ev, a.out, dry, repo, token, manifest, lock=a.lock)
        if ev["tier"] >= 2: print(f"  -> delivered: {res}")
    while True:
        print(f"[{time.strftime('%H:%M:%S')}] polling {len(pkgs)} packages")
        run_once(pkgs, None, state, time.time(), a.grace, default_tags, on_event)
        store.save(state, a.state)
        if a.once or not a.interval:
            break
        time.sleep(a.interval)

if __name__ == "__main__":
    main()                         