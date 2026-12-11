"""Rollback proposal: pin a dependency back to the last known-good version.

Nothing is ever merged. Dry-run writes a patch file; live mode opens a pull request
through the GitHub REST API (branch + file update + PR) for a human to review."""
import base64, difflib, json, os, re
from pathlib import Path
import requests

def pin_text(text, pkg, bad, good):
    """Replace "pkg": "<spec containing bad>" with the good version, keep the rest."""
    pat = re.compile(r'("%s"\s*:\s*")([\^~>=<\s]*)%s(")' % (re.escape(pkg), re.escape(bad)))
    return pat.subn(lambda m: m.group(1) + good + m.group(3), text)

def propose(pkg, bad, good, manifest, out_dir, dry_run=True, repo=None, token=None, log=print):
    manifest = Path(manifest)
    if not manifest.exists() or not good:
        return {"status": "no-manifest"}
    old = manifest.read_text(encoding="utf-8")
    new, n = pin_text(old, pkg, bad, good)
    if n == 0:
        return {"status": "not-a-dependency", "note": f"{manifest} does not pin {pkg}@{bad}; nothing to roll back"}
    diff = "".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True),
                                        f"a/{manifest.name}", f"b/{manifest.name}"))
    d = Path(out_dir) / "rollback"
    d.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", f"{pkg}-{bad}")
    patch = d / f"{safe}.patch"
    patch.write_text(diff, encoding="utf-8")
    if dry_run or not (repo and token):
        return {"status": "patch-written", "path": str(patch), "diff": diff}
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
    pr = requests.post(f"{api}/pulls", headers=h, timeout=30, json={
        "title": f"[DriftGuard] Roll back {pkg} {bad} -> {good}", "head": branch, "base": base,
        "body": f"DriftGuard flagged **{pkg}@{bad}** at Tier 3. This PR pins the dependency back to the last "
                f"known-good version **{good}**.\n\nA human must review and merge. DriftGuard never merges automatically."})
    pr.raise_for_status()
    return {"status": "pr-opened", "url": pr.json().get("html_url"), "diff": diff}