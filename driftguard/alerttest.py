"""Send one synthetic Tier 3 alert through the real delivery path (issue, rollback pull request, webhook).

Run it from the 'DriftGuard alert test' workflow to prove that alerts reach you. Without a token it runs as a dry run."""
import argparse, os
from . import alerts

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="out/alerttest")
    ap.add_argument("--manifest", default="demo-app/package.json")
    a = ap.parse_args()
    token, repo = os.environ.get("GITHUB_TOKEN"), os.environ.get("GITHUB_REPOSITORY")
    dry = not (token and repo)
    ev = {"pkg": "axios", "version": "1.14.0", "published": "2026-03-27T19:01:40.915Z", "publisher": "synthetic-test",
          "score": 135, "tier": 3, "grace": False, "last_known_good": "1.13.6",
          "action": "HIGH CONFIDENCE (synthetic test). Proposed: block this release and open a rollback PR. A human must approve; nothing is merged automatically.",
          "signals": [["Install script added", 35, "Synthetic test signal."], ["CI/CD bypass", 30, "Synthetic test signal."],
                      ["New publisher", 25, "Synthetic test signal."], ["No matching Git tag", 25, "Synthetic test signal."]],
          "report": "synthetic alert for delivery testing", "test": True}
    res = alerts.emit(ev, a.out, dry, repo, token, a.manifest)
    print("mode:", "DRY RUN (no token)" if dry else "LIVE")
    for k, v in res.items():
        print(f"  {k}: {v if not isinstance(v, dict) else {x: y for x, y in v.items() if x != 'diff'}}")

if __name__ == "__main__":
    main()