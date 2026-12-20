"""DriftGuard scoring engine: per-package baseline, eight drift signals, three tiers."""
from collections import Counter
from dataclasses import dataclass, field
from typing import Optional

CI_PUBLISHERS = {"GitHub Actions"}
WINDOW, HOUR_WINDOW, MIN_HISTORY = 5, 20, 10

WEIGHTS = {
    "install_script_added": 35, "ci_bypass": 30, "new_publisher": 25,
    "provenance_missing": 25, "no_git_tag": 25, "new_dependency": 15,
    "publisher_differs": 10, "unusual_hour": 10,
}
NAMES = {
    "install_script_added": "Install script added", "ci_bypass": "CI/CD bypass",
    "new_publisher": "New publisher", "provenance_missing": "Provenance missing",
    "no_git_tag": "No matching Git tag", "new_dependency": "New dependency",
    "publisher_differs": "Publisher differs from usual", "unusual_hour": "Unusual publish hour",
}
TIER_NAMES = {0: "clean", 1: "TIER 1", 2: "TIER 2", 3: "TIER 3"}
ACTIONS = {
    0: "No action needed.",
    1: "Log only. No alert is sent; kept for audit and trend review.",
    2: "ALERT a human. Hold the update, pin to the last known-good version, notify the security team.",
    3: "HIGH CONFIDENCE. Proposed: block this release in CI/CD and open a rollback PR to the last "
       "known-good version. A human must approve; nothing is merged automatically.",
}

@dataclass
class Release:
    v: str
    t: str                      # ISO publish time (UTC)
    pub: str                    # publishing account recorded by the registry
    inst: int = 0               # has preinstall/install/postinstall script
    prov: int = 0               # has provenance attestation
    deps: list = field(default_factory=list)
    tag: Optional[int] = None   # 1 / 0 = matching Git tag exists / missing, None = unknown

@dataclass
class Result:
    score: int
    tier: int
    signals: list               # (key, weight, reason)

def tier_of(score):
    return 3 if score >= 70 else 2 if score >= 40 else 1 if score > 0 else 0

def evaluate(hist, i, grace_active=False, disabled=()):
    """Score hist[i] against the package's own earlier releases hist[:i]."""
    r = hist[i]
    recent = hist[max(0, i - WINDOW):i]
    seen = {x.pub for x in hist[:i]}
    usual = Counter(x.pub for x in recent).most_common(1)[0][0]
    f = {}
    if r.pub not in seen:
        f["new_publisher"] = f"'{r.pub}' has never published this package before."
    elif r.pub != usual:
        f["publisher_differs"] = f"Recent releases were published by '{usual}', not '{r.pub}'."
    if all(x.pub in CI_PUBLISHERS for x in recent) and r.pub not in CI_PUBLISHERS:
        f["ci_bypass"] = "The last five releases came from the automated pipeline; this one was published by an account."
    if all(x.prov for x in recent) and not r.prov:
        f["provenance_missing"] = "Earlier releases carried build provenance; this one does not."
    if r.inst and not any(x.inst for x in recent):
        f["install_script_added"] = "None of the last five releases ran install-time scripts; this one does."
    known = set().union(*[set(x.deps) for x in recent])
    new = sorted(set(r.deps) - known)
    if new:
        f["new_dependency"] = f"{', '.join(new)} not declared by the last five releases."
    hours = {int(x.t[11:13]) for x in hist[max(0, i - HOUR_WINDOW):i]}
    if int(r.t[11:13]) not in hours:
        f["unusual_hour"] = f"Hour {r.t[11:13]}:00 UTC is outside this package's usual publishing hours."
    if (not grace_active and r.tag is not None and not r.tag and all(x.tag for x in recent)):
        f["no_git_tag"] = "The last five releases had a matching Git tag; this one has none."
    for k in disabled:
        f.pop(k, None)
    sigs = [(k, WEIGHTS[k], why) for k, why in f.items()]
    sigs.sort(key=lambda s: -s[1])
    score = sum(s[1] for s in sigs)
    return Result(score, tier_of(score), sigs)

def last_known_good(hist, i):
    """Most recent earlier release that would not itself have raised an alert.
    Releases of the same major version line are preferred, so a rollback never jumps across a major version."""
    major = hist[i].v.split(".")[0]
    for same_line in (True, False):
        for j in range(i - 1, MIN_HISTORY - 1, -1):
            if same_line and hist[j].v.split(".")[0] != major:
                continue
            if evaluate(hist, j).tier < 2:
                return hist[j].v
    return hist[i - 1].v if i > 0 else None

def explain(pkg, hist, i, res, lkg=None, note=""):
    r = hist[i]
    lines = [f"Release : {pkg}@{r.v}   published {r.t} by {r.pub}",
             f"Score   : {res.score}      Classification: {TIER_NAMES[res.tier]}{note}"]
    if res.signals:
        lines.append("Triggered signals and reasons:")
        lines += [f"  +{w:<3}{NAMES[k]}: {why}" for k, w, why in res.signals]
    else:
        lines.append("Triggered signals: none (matches this package's normal behavior)")
    lines.append(f"Action  : {ACTIONS[res.tier]}")
    if lkg and res.tier >= 2:
        lines.append(f"Last known-good version: {lkg}")
    return "\n".join(lines)