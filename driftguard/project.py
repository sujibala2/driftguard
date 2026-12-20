"""Read a real project's package.json and package-lock.json."""
import json

def direct_deps(manifest_text, dev=True):
    d = json.loads(manifest_text)
    out = {}
    secs = ["dependencies", "optionalDependencies"] + (["devDependencies"] if dev else [])
    for sec in secs:
        out.update(d.get(sec) or {})
    return out

def lock_pairs(lock_text):
    """Set of (package name, exact version) pairs in a package-lock.json (v1, v2 and v3), transitive ones included."""
    d = json.loads(lock_text)
    pairs = set()
    if "packages" in d:                                   # lockfileVersion 2 and 3
        for key, info in d["packages"].items():
            if not key or info.get("link") or not info.get("version"):
                continue
            res = info.get("resolved", "")
            if res and "registry.npmjs.org" not in res:   # git, file or private registry sources are skipped
                continue
            pairs.add((key.split("node_modules/")[-1], info["version"]))
    else:                                                 # lockfileVersion 1
        def walk(deps):
            for name, info in (deps or {}).items():
                if info.get("version") and not info["version"].startswith(("file:", "git", "http")):
                    pairs.add((name, info["version"]))
                walk(info.get("dependencies"))
        walk(d.get("dependencies"))
    return pairs

def lock_names(lock_text):
    return {n for n, _ in lock_pairs(lock_text)}