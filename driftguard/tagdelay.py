"""Measure how long after an npm release the matching Git tag appears (to justify the tag grace period).

Run on a schedule. For every NEW stable release of the watched packages it records when the release was
published and when the tag was first seen. Results accumulate in data/tagdelay/observations.json.
Use --report to summarize them."""
import argparse, json, statistics, time
from datetime import datetime
from pathlib import Path
from . import registry

FILE = Path("data/tagdelay/observations.json")
GIVE_UP = 7 * 24 * 3600          # stop waiting for a tag after seven days

def epoch(iso):
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()

def load(path=FILE):
    if Path(path).exists():
        return json.loads(Path(path).read_text(encoding="utf-8"))
    return {"seen": {}, "pending": {}, "done": []}

def save(state, path=FILE):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(state, indent=1, sort_keys=True), encoding="utf-8")

def poll(pkgs, state, now, fetch=registry.fetch_packument, tags_fn=registry.git_tags, log=print):
    repos = {}
    for pkg in pkgs:
        try:
            pack = fetch(pkg)
        except Exception as e:
            log(f"  {pkg}: skipped ({type(e).__name__})"); continue
        repos[pkg] = registry.repo_url(pack)
        stable = [v for v in pack.get("versions", {}) if "-" not in v and v in pack.get("time", {})]
        if pkg not in state["seen"]:                   # first run: remember existing releases silently
            state["seen"][pkg] = sorted(stable); log(f"  {pkg}: {len(stable)} existing releases noted"); continue
        for v in sorted(set(stable) - set(state["seen"][pkg])):
            state["seen"][pkg].append(v)
            state["pending"][f"{pkg}@{v}"] = {"pkg": pkg, "version": v, "published": epoch(pack["time"][v]),
                                              "first_seen": now, "prev_check": None}
            log(f"  NEW {pkg}@{v}")
    cache = {}
    for key, it in list(state["pending"].items()):
        pkg = it["pkg"]
        if pkg not in repos:
            continue                                   # package could not be fetched this time
        if pkg not in cache:
            cache[pkg] = tags_fn(repos[pkg])
        if registry.has_tag(cache[pkg], pkg, it["version"]):
            state["done"].append({**it, "tagged_at": now, "tagged": True}); del state["pending"][key]
            log(f"  tag found for {key} ({(now - it['published'])/60:.0f} min after publish)")
        elif now - it["first_seen"] > GIVE_UP:
            state["done"].append({**it, "tagged_at": None, "tagged": False}); del state["pending"][key]
            log(f"  no tag after 7 days: {key}")
        else:
            it["prev_check"] = now

def pct(vals, q):
    v = sorted(vals)
    return v[int(q * (len(v) - 1))] if v else float("nan")

def report(state):
    done = state["done"]
    n_pend = len(state["pending"])
    first = [d for d in done if d["tagged"] and d["prev_check"] is None]       # tag already there at first sight
    later = [d for d in done if d["tagged"] and d["prev_check"] is not None]   # tag appeared after we first looked
    never = [d for d in done if not d["tagged"]]
    total = len(done) + n_pend
    print(f"Observed new stable releases: {total} | resolved {len(done)} | still waiting {n_pend}")
    if not done:
        return
    print(f"  tag present when first looked at : {len(first)} ({100*len(first)/len(done):.1f}% of resolved)")
    print(f"  tag appeared later               : {len(later)} ({100*len(later)/len(done):.1f}%)")
    print(f"  no tag after 7 days              : {len(never)} ({100*len(never)/len(done):.1f}%)")
    if first:
        d = [(x["first_seen"] - x["published"]) / 60 for x in first]
        print(f"  first look came {statistics.median(d):.0f} min (median) after publish for the first group (polling delay)")
    if later:
        lag = [(x["tagged_at"] - x["published"]) / 60 for x in later]
        print(f"  lag until the tag was seen, tag-appeared-later group (minutes): median {statistics.median(lag):.0f} | 90th {pct(lag,.9):.0f} | 95th {pct(lag,.95):.0f} | max {max(lag):.0f}")
    print("\n  Share of resolved releases whose tag was confirmed within G minutes of publish:")
    for g in (30, 60, 120, 360, 1440):
        ok = sum(1 for x in done if x["tagged"] and (x["tagged_at"] if x["prev_check"] is not None else x["first_seen"]) - x["published"] <= g * 60)
        print(f"    G = {g:>5} min : {ok}/{len(done)} = {100*ok/len(done):.1f}%")
    by = {}
    for x in done:
        by.setdefault(x["pkg"], []).append(x)
    print("\n  Releases per package: " + ", ".join(f"{p} {len(v)}" for p, v in sorted(by.items(), key=lambda kv: -len(kv[1]))[:12]))

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--packages", default="config/tagdelay_packages.txt")
    ap.add_argument("--file", default=str(FILE))
    ap.add_argument("--report", action="store_true")
    a = ap.parse_args()
    state = load(a.file)
    if a.report:
        report(state); return
    pkgs = [l.strip() for l in Path(a.packages).read_text().splitlines() if l.strip() and not l.startswith("#")]
    print(f"[{time.strftime('%H:%M:%S')}] checking {len(pkgs)} packages; {len(state['pending'])} releases waiting for a tag")
    poll(pkgs, state, time.time())
    save(state, a.file)

if __name__ == "__main__":
    main()