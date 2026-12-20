"""Rollback proposal: pin a dependency back to the last known-good version.

Direct dependencies are pinned in package.json. Indirect (transitive) ones get an npm "overrides" entry.
Nothing is ever merged. Dry-run writes a patch file; live mode opens a pull request through the
GitHub REST API (branch, file update, PR) for a human to review."""
import base64, difflib, json, os, re
from pathlib import Path
import requests
from . import project

def pin_text(text, pkg, bad, good):
    """Simple textual pin (kept from the first version): "pkg": "<spec containing bad>" -> good."""
    pat = re.compile(r'("%s"\s*:\s*")([\^~>=<\s]*)%s(")' % (re.escape(pkg), re.escape(bad)))
    return pat.subn(lambda m: m.group(1) + good + m.group(3), text)

def _indent(text):
    m = re.search(r'\n([ \t]+)"', text)
    return m.group(1) if m else 2

def pin_manifest(text, pkg, bad, good, in_lock=False):
    """Return (new_text, mode). mode is 'dependency', 'override' or None when nothing applies."""
    try:
        d = json.loads(text)
    except Exception:
        return text, None
    mode = None
    for sec in ("dependencies", "devDependencies", "optionalDependencies"):
        if pkg in (d.get(sec) or {}):
            d[sec][pkg] = good
            mode = "dependency"
    if mode is None and in_lock:
        d.setdefault("overrides", {})[pkg] = good
        mode = "override"
    if mode is None:
        return text, None
    out = json.dumps(d, indent=_indent(text), ensure_ascii=False)
    return out + ("\n" if text.endswith("\n") else ""), mode

def propose(pkg, bad, good, manifest, out_dir, dry_run=True, repo=None, token=None, log=print, lock=None):
    manifest = Path(manifest)
    if not manifest.exists() or not good:
        return {"status": "no-manifest"}
    in_lock = False
    if lock and Path(lock).exists():
        in_lock = pkg in project.lock_names(Path(lock).read_text(encoding="utf-8"))
    old = manifest.read_text(encoding="utf-8")
    new, mode = pin_manifest(old, pkg, bad, good, in_lock)
    if mode is None:
        return {"status": "not-a-dependency", "note": f"{pkg} is not used by {manifest}; nothing to roll back"}
    diff = "".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True),
                                        f"a/{manifest.name}", f"b/{manifest.name}"))
    d = Path(out_dir) / "rollback"
    d.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", f"{pkg}-{bad}")
    patch = d / f"{safe}.patch"
    patch.write_text(diff, encoding="utf-8")
    if dry_run or not (repo and token):
        return {"status": "patch-written", "mode": mode, "path": str(patch), "diff": diff}
    api = f"https://api.github.com/repos/{repo}"
    h = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    base = requests.get(api, headers=h, timeout=30).json()["default_branch"]
    sha = requests.get(f"{api}/git/ref/heads/{base}", headers=h, timeout=30).json()["object"]["sha"]
    branch = f"driftguard/rollback-{safe}"
    requests.post(f"{api}/git/refs", headers=h, timeout=30, json={"ref": f"refs/heads/{branch}", "sha": sha}).raise_for_status()
    path = os.path.relpath(manifest).replace("\\", "/")
    cur = requests.get(f"{api}/contents/{path}", headers=h, params={"ref": base}, timeout=30).json()
    requests.put(f"{api}/contents/{path}", headers=h, timeout=30, json={
        "message": f"DriftGuard: pin {pkg} back to {good} (flagged {bad})",
        "content": base64.b64encode(new.encode()).decode(), "sha": cur["sha"], "branch": branch}).raise_for_status()
    how = "pinned in package.json" if mode == "dependency" else "added to the npm `overrides` section (indirect dependency)"
    pr = requests.post(f"{api}/pulls", headers=h, timeout=30, json={
        "title": f"[DriftGuard] Roll back {pkg} {bad} -> {good}", "head": branch, "base": base,
        "body": f"DriftGuard flagged **{pkg}@{bad}** at Tier 3. `{pkg}` is now {how} at the last known-good version **{good}**.\n\n"
                f"If the project has a lock file, run `npm install` on this branch to refresh it before merging.\n\n"
                f"A human must review and merge. DriftGuard never merges automatically."})
    pr.raise_for_status()
    return {"status": "pr-opened", "mode": mode, "url": pr.json().get("html_url"), "diff": diff}