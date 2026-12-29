"""Alert delivery: log file for every tier, GitHub issue for Tier 2+, rollback proposal for Tier 3,
an e-mail to the owner, and an optional chat webhook (Slack-compatible)."""
import json, os, re, smtplib, time
from email.message import EmailMessage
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

def _webhook(ev):
    url = os.environ.get("DRIFTGUARD_WEBHOOK_URL")
    if not url:
        return None
    text = (f"[DriftGuard] {TIER_NAMES[ev['tier']]}: {ev['pkg']}@{ev['version']} (score {ev['score']}). "
            f"{ev['action']} Last known-good version: {ev['last_known_good']}")
    try:
        requests.post(url, json={"text": text}, timeout=15).raise_for_status()
        return "sent"
    except Exception as e:
        return f"failed ({type(e).__name__})"

def build_email(ev, link=None):
    """Plain-text e-mail for one alert."""
    prefix = "TEST ALERT " if ev.get("test") else ""
    msg = EmailMessage()
    msg["Subject"] = f"{prefix}[DriftGuard] {TIER_NAMES[ev['tier']]}: {ev['pkg']}@{ev['version']} (score {ev['score']})"
    sig = "\n".join(f"  +{w:<3}{n}: {why}" for n, w, why in ev["signals"])
    body = (f"Package   : {ev['pkg']}@{ev['version']}\nPublished : {ev['published']} by {ev['publisher']}\n"
            f"Score     : {ev['score']} ({TIER_NAMES[ev['tier']]})\n\nTriggered signals:\n{sig}\n\n"
            f"Recommended action: {ev['action']}\nLast known-good version: {ev['last_known_good']}\n")
    if link:
        body += f"\nDetails: {link}\n"
    body += "\nDriftGuard proposes; a human decides. Nothing is changed automatically.\n"
    msg.set_content(body)
    return msg

def _email(ev, link=None):
    """Send the alert by e-mail when SMTP settings are present (environment variables / GitHub secrets)."""
    user, pwd, to = (os.environ.get(k) for k in ("DRIFTGUARD_SMTP_USER", "DRIFTGUARD_SMTP_PASSWORD", "DRIFTGUARD_EMAIL_TO"))
    if not (user and pwd and to):
        return None
    host = os.environ.get("DRIFTGUARD_SMTP_HOST") or "smtp.gmail.com"
    port = int(os.environ.get("DRIFTGUARD_SMTP_PORT") or 587)
    msg = build_email(ev, link)
    msg["From"], msg["To"] = os.environ.get("DRIFTGUARD_EMAIL_FROM") or user, to
    try:
        with smtplib.SMTP(host, port, timeout=30) as s:
            s.starttls()
            s.login(user, pwd)
            s.send_message(msg)
        return "sent"
    except Exception as e:
        return f"failed ({type(e).__name__})"

def emit(ev, out_dir="out", dry_run=True, repo=None, token=None, manifest="demo-app/package.json",
         rollback_min_tier=3, log=print, lock=None):
    out = Path(out_dir); out.mkdir(parents=True, exist_ok=True)
    rec = dict(ev, logged_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    with open(out / "alerts.log", "a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")
    result = {"logged": True}
    live = not dry_run and bool(repo and token)
    if ev["tier"] >= 2:
        title = f"[DriftGuard] {TIER_NAMES[ev['tier']]}: {ev['pkg']}@{ev['version']} (score {ev['score']})"
        if ev.get("test"):
            title = "TEST ALERT " + title
        body = _issue_body(ev)
        if not live:
            d = out / "issues"; d.mkdir(exist_ok=True)
            name = re.sub(r"[^A-Za-z0-9._-]", "_", f"{ev['pkg']}-{ev['version']}") + ".md"
            (d / name).write_text(f"# {title}\n\n{body}\n", encoding="utf-8")
            result["issue"] = f"out/issues/{name} (dry run)"
        else:
            r = requests.post(f"https://api.github.com/repos/{repo}/issues", timeout=30,
                headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
                json={"title": title, "body": body})
            r.raise_for_status(); result["issue"] = r.json().get("html_url")
            result["webhook"] = _webhook(ev)
            result["email"] = _email(ev, result["issue"])
    if ev["tier"] >= rollback_min_tier:
        try:
            result["rollback"] = rollback.propose(ev["pkg"], ev["version"], ev["last_known_good"], manifest,
                                                  out, not live, repo, token, log, lock)
        except Exception as e:                # for example the rollback branch already exists; the alert itself was delivered
            result["rollback"] = {"status": f"failed ({type(e).__name__})"}
    return result