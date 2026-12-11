"""npm registry access and Git tag lookup."""
import os, re, subprocess, time
from urllib.parse import quote
import requests
from .engine import Release

DEFAULT_REGISTRY = os.environ.get("NPM_REGISTRY", "https://registry.npmjs.org")
HEADERS = {"User-Agent": "DriftGuard-student-project/1.0"}

def fetch_packument(name, base=None, tries=5):
    base = (base or DEFAULT_REGISTRY).rstrip("/")
    url = f"{base}/{quote(name, safe='@')}"
    for attempt in range(1, tries + 1):
        try:
            r = requests.get(url, headers=HEADERS, timeout=60)
            r.raise_for_status()
            return r.json()
        except requests.exceptions.RequestException:
            if attempt == tries:
                raise
            time.sleep(2 * attempt)

def normalize_repo(url):
    if not url:
        return None
    m = re.search(r"github\.com[:/]+([^/]+)/([^/#]+?)(?:\.git)?(?:#.*)?$", url)
    if m:
        return f"https://github.com/{m.group(1)}/{m.group(2)}.git"
    m = re.match(r"github:([^/]+)/(.+)$", url)
    return f"https://github.com/{m.group(1)}/{m.group(2)}.git" if m else None

def repo_url(pack):
    repo = pack.get("repository")
    return normalize_repo(repo.get("url") if isinstance(repo, dict) else repo)

def git_tags(url, timeout=120):
    """Tag names of a GitHub repository, via 'git ls-remote' (no API key needed)."""
    if not url:
        return set()
    try:
        o = subprocess.run(["git", "ls-remote", "--tags", url], capture_output=True,
                           text=True, timeout=timeout)
    except Exception:
        return set()
    tags = set()
    for line in o.stdout.splitlines():
        if "\t" in line:
            tags.add(line.split("\t")[1].replace("refs/tags/", "").replace("^{}", ""))
    return tags

def has_tag(tags, pkg, v):
    short = pkg.split("/")[-1]
    return int(any(x in tags for x in (v, "v" + v, f"{pkg}@{v}", f"{short}@{v}", f"{short}-{v}", f"v{short}@{v}")))

def to_releases(pack, tags=None, pkg=None):
    """Packument -> list of Release sorted by publish time."""
    pkg = pkg or pack.get("name", "")
    times = pack.get("time", {})
    out = []
    for v, info in pack.get("versions", {}).items():
        t = times.get(v)
        if not t:
            continue
        user = info.get("_npmUser") or {}
        scripts = info.get("scripts") or {}
        out.append(Release(
            v=v, t=t, pub=user.get("name"),
            inst=int(any(k in scripts for k in ("preinstall", "install", "postinstall"))),
            prov=int(bool((info.get("dist") or {}).get("attestations"))),
            deps=sorted((info.get("dependencies") or {}).keys()),
            tag=None if tags is None else has_tag(tags, pkg, v)))
    out.sort(key=lambda r: r.t)
    return out