"""Alert delivery: log file for every tier, GitHub issue for Tier 2+, rollback proposal for Tier 3."""
import json, os, re, time
from pathlib import Path
import requests
from . import rollback
from .engine import TIER_NAMES

def _issue_body(ev):
    rows = "\n".join(f"| +{w} | {n} | {why} |" for n, w, why in ev["signals"])
    return (f"**Package:** `{ev['pkg']}@{ev['version']}`  \n**Published:** {ev['published']} by `{ev['publisher']}`  \n"
            f"**Score:** {ev['score']} ({TIER_NAMES[ev['tier']]})\n\n| Weight | Signal | Reason |\n|---|---|---|\n{rows}\n\n"
            f"**Recommended action:** {ev['action']}\n\n**Last known-good version:** `{ev['last_known_good']}`\n\n"
            f"_DriftGuard proposes; a human decides. Nothing is changed automatically._")

def emit(ev, out_dir="out", dry_run=True, repo=None, token=None, manifest="demo-app/package.json",
         rollback_min_tier=3, log=print):
    out = Path(out_dir); out.mkdir(parents=True, exist_ok=True)
    rec = dict(ev, logged_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    with open(out / "alerts.log", "a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")
    result = {"logged": True}
    if ev["tier"] >= 2:
        title = f"[DriftGuard] {TIER_NAMES[ev['tier']]}: {ev['pkg']}@{ev['version']} (score {ev['score']})"
        body = _issue_body(ev)
        if dry_run or not (repo and token):
            d = out / "issues"; d.mkdir(exist_ok=True)
            name = re.sub(r"[^A-Za-z0-9._-]", "_", f"{ev['pkg']}-{ev['version']}") + ".md"
            (d / name).write_text(f"# {title}\n\n{body}\n", encoding="utf-8")
            result["issue"] = f"out/issues/{name} (dry run)"
        else:
            r = requests.post(f"https://api.github.com/repos/{repo}/issues", timeout=30,
                headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
                json={"title": title, "body": body})
            r.raise_for_status(); result["issue"] = r.json().get("html_url")
    if ev["tier"] >= rollback_min_tier:
        result["rollback"] = rollback.propose(ev["pkg"], ev["version"], ev["last_known_good"], manifest,
                                              out, dry_run, repo, token, log)
    return result