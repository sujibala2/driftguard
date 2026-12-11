"""CI/CD gate: fail a pull request that moves a dependency to a release that looks hijacked."""
import argparse, json, os, re, subprocess, sys
from . import registry
from .engine import MIN_HISTORY, evaluate, explain, last_known_good

def deps_of(text):
    d = json.loads(text)
    out = {}
    for sec in ("dependencies", "devDependencies"):
        out.update(d.get(sec, {}))
    return out

def exact(spec):
    m = re.fullmatch(r"[\^~=v\s]*(\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?)", spec.strip())
    return m.group(1) if m else None

def check(pkg, ver, base=None, tags_fn=None):
    pack = registry.fetch_packument(pkg, base)
    if ver not in pack.get("versions", {}):
        return {"status": "missing", "msg": f"{pkg}@{ver} is not in the registry (removed or never published)."}
    tags = (tags_fn or (lambda p, k: registry.git_tags(registry.repo_url(k))))(pkg, pack)
    rel = registry.to_releases(pack, tags, pkg)
    idx = next(i for i, r in enumerate(rel) if r.v == ver)
    if idx < MIN_HISTORY:
        return {"status": "short", "msg": f"{pkg}@{ver}: too little history to score."}
    # releases younger than one hour: the Git tag may simply not exist yet
    from datetime import datetime, timezone
    age = (datetime.now(timezone.utc) - datetime.fromisoformat(rel[idx].t.replace("Z", "+00:00"))).total_seconds()
    res = evaluate(rel, idx, grace_active=age < 3600)
    return {"status": "ok", "tier": res.tier, "score": res.score,
            "report": explain(pkg, rel, idx, res, last_known_good(rel, idx))}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("manifest")
    ap.add_argument("--base", help="git ref to compare against, e.g. origin/main")
    ap.add_argument("--base-file", help="old package.json file (alternative to --base)")
    a = ap.parse_args()
    head = deps_of(open(a.manifest, encoding="utf-8").read())
    old = {}
    if a.base_file:
        old = deps_of(open(a.base_file, encoding="utf-8").read())
    elif a.base:
        try:
            old = deps_of(subprocess.check_output(["git", "show", f"{a.base}:{a.manifest}"], text=True))
        except Exception:
            old = {}
    changed = {k: v for k, v in head.items() if old.get(k) != v}
    lines, fail = ["## DriftGuard dependency gate", ""], False
    if not changed:
        lines.append("No dependency changes to check.")
    for pkg, spec in sorted(changed.items()):
        ver = exact(spec)
        if not ver:
            lines.append(f"- `{pkg}` `{spec}`: not an exact version, skipped."); continue
        r = check(pkg, ver)
        if r["status"] != "ok":
            fail = fail or r["status"] == "missing"
            lines.append(f"- `{pkg}@{ver}`: {'FAIL' if r['status']=='missing' else 'skipped'}: {r['msg']}")
        elif r["tier"] >= 2:
            fail = True; lines += [f"- `{pkg}@{ver}`: **BLOCKED (Tier {r['tier']}, score {r['score']})**", "", "```", r["report"], "```"]
        else:
            lines.append(f"- `{pkg}@{ver}`: passed (score {r['score']}, Tier {r['tier']})")
    text = "\n".join(lines)
    print(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8").write(text + "\n")
    sys.exit(1 if fail else 0)

if __name__ == "__main__":
    main()