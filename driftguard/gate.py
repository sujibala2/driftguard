"""CI/CD gate: fail a pull request that moves a dependency to a release that looks hijacked.

With --lock it checks every package whose resolved version changed in package-lock.json,
including transitive dependencies. Without it, only exact versions in package.json are checked."""
import argparse, os, re, subprocess, sys
from datetime import datetime, timezone
from . import project, registry
from .engine import MIN_HISTORY, evaluate, explain, last_known_good

def exact(spec):
    m = re.fullmatch(r"[\^~=v\s]*(\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?)", spec.strip())
    return m.group(1) if m else None

def deps_of(text):                      # kept for compatibility with the earlier version
    return project.direct_deps(text)

_cache = {}
def _packument(pkg, base):
    if pkg not in _cache:
        pack = registry.fetch_packument(pkg, base)
        _cache[pkg] = (pack, registry.git_tags(registry.repo_url(pack)))
    return _cache[pkg]

def check(pkg, ver, base=None, tags_fn=None):
    pack, tags = _packument(pkg, base)
    if tags_fn:
        tags = tags_fn(pkg, pack)
    if ver not in pack.get("versions", {}):
        return {"status": "missing", "msg": f"{pkg}@{ver} is not in the registry (removed or never published)."}
    rel = registry.to_releases(pack, tags, pkg)
    idx = next(i for i, r in enumerate(rel) if r.v == ver)
    if idx < MIN_HISTORY:
        return {"status": "short", "msg": f"{pkg}@{ver}: too little history to score."}
    age = (datetime.now(timezone.utc) - datetime.fromisoformat(rel[idx].t.replace("Z", "+00:00"))).total_seconds()
    res = evaluate(rel, idx, grace_active=age < 3600)      # a Git tag may not exist yet for a brand-new release
    return {"status": "ok", "tier": res.tier, "score": res.score,
            "report": explain(pkg, rel, idx, res, last_known_good(rel, idx))}

def _git_show(ref, path):
    try:
        return subprocess.check_output(["git", "show", f"{ref}:{path}"], text=True, stderr=subprocess.DEVNULL)
    except Exception:
        return None

def main():
    ap = argparse.ArgumentParser(description="DriftGuard dependency gate")
    ap.add_argument("manifest", help="path to package.json")
    ap.add_argument("--lock", help="path to package-lock.json (checks transitive dependencies too)")
    ap.add_argument("--base", help="git ref to compare with, e.g. origin/main")
    ap.add_argument("--base-file", help="old package.json (alternative to --base)")
    ap.add_argument("--base-lock-file", help="old package-lock.json (alternative to --base)")
    ap.add_argument("--max", type=int, default=60, help="maximum number of changed packages to check")
    ap.add_argument("--fail-tier", type=int, default=2, choices=[2, 3],
                    help="lowest tier that fails the check (2 = alert level, 3 = only high confidence); lower tiers are shown as warnings")
    ap.add_argument("--allow-file", default=".driftguard-allow",
                    help="file with one approved 'package@version' per line (a human reviewed these)")
    a = ap.parse_args()

    todo = []                                              # (name, version) pairs to check
    if a.lock:
        head = project.lock_pairs(open(a.lock, encoding="utf-8").read())
        old_text = open(a.base_lock_file, encoding="utf-8").read() if a.base_lock_file else (_git_show(a.base, a.lock) if a.base else None)
        old = project.lock_pairs(old_text) if old_text else set()
        todo = sorted(head - old)
    else:
        head = project.direct_deps(open(a.manifest, encoding="utf-8").read())
        old_text = open(a.base_file, encoding="utf-8").read() if a.base_file else (_git_show(a.base, a.manifest) if a.base else None)
        old = project.direct_deps(old_text) if old_text else {}
        todo = sorted((k, exact(v)) for k, v in head.items() if old.get(k) != v and exact(v))

    allowed = set()
    if os.path.exists(a.allow_file):
        allowed = {l.split("#")[0].strip() for l in open(a.allow_file, encoding="utf-8") if l.split("#")[0].strip()}
    lines, fail, skipped = ["## DriftGuard dependency gate", ""], False, 0
    if len(todo) > a.max:
        skipped = len(todo) - a.max
        todo = todo[:a.max]
    if not todo:
        lines.append("No changed dependency versions to check.")
    for pkg, ver in todo:
        if f"{pkg}@{ver}" in allowed:
            lines.append(f"- `{pkg}@{ver}`: approved by a human ({a.allow_file})"); continue
        try:
            r = check(pkg, ver)
        except Exception as e:
            lines.append(f"- `{pkg}@{ver}`: skipped ({type(e).__name__})"); continue
        if r["status"] == "missing":
            fail = True; lines.append(f"- `{pkg}@{ver}`: **FAIL**: {r['msg']}")
        elif r["status"] != "ok":
            lines.append(f"- `{pkg}@{ver}`: skipped: {r['msg']}")
        elif r["tier"] >= 2:
            blocked = r["tier"] >= a.fail_tier
            fail = fail or blocked
            lines += [f"- `{pkg}@{ver}`: **{'BLOCKED' if blocked else 'WARNING'} (Tier {r['tier']}, score {r['score']})**", "", "```", r["report"], "```",
                      f"To approve after review, add `{pkg}@{ver}` to {a.allow_file}." if blocked else ""]
        else:
            lines.append(f"- `{pkg}@{ver}`: passed (score {r['score']}, Tier {r['tier']})")
    if skipped:
        lines.append(f"\n{skipped} more changed packages were not checked (limit {a.max}; raise it with --max).")
    lines.append(f"\nChecked {len(todo)} changed package versions.")
    text = "\n".join(lines)
    print(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8").write(text + "\n")
    sys.exit(1 if fail else 0)

if __name__ == "__main__":
    main()