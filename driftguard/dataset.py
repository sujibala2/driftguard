"""Download the evaluation dataset: full release histories and Git tags of 30 popular npm packages
plus every package named in data/eval/incidents.json."""
import argparse, json
from pathlib import Path
from . import registry

PKGS = ["axios", "chalk", "debug", "lodash", "express", "react", "moment", "commander", "uuid", "semver",
        "glob", "yargs", "inquirer", "rimraf", "mkdirp", "async", "bluebird", "underscore", "body-parser", "cors",
        "dotenv", "ws", "tslib", "minimist", "chokidar", "ora", "execa", "zod", "nanoid", "@ctrl/tinycolor"]
OUT = Path(__file__).resolve().parents[1] / "data" / "eval"

def packages():
    pk = list(PKGS)
    f = OUT / "incidents.json"
    if f.exists():
        for inc in json.loads(f.read_text(encoding="utf-8")):
            if inc["package"] not in pk:
                pk.append(inc["package"])
    return pk

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", help="comma separated package names (for a quick test)")
    a = ap.parse_args()
    pkgs = a.only.split(",") if a.only else packages()
    OUT.mkdir(parents=True, exist_ok=True)
    data, tags = {}, {}
    for n, p in enumerate(pkgs, 1):
        try:
            pack = registry.fetch_packument(p)
        except Exception as e:
            print(f"[{n}/{len(pkgs)}] {p}: FAILED ({type(e).__name__})"); continue
        rels = registry.to_releases(pack, None, p)
        repo = pack.get("repository")
        repo = repo.get("url") if isinstance(repo, dict) else repo
        data[p] = {"repo": repo,
                   "time": {k: v for k, v in pack.get("time", {}).items() if k not in ("created", "modified")},
                   "rows": [{"v": r.v, "t": r.t, "pub": r.pub, "inst": r.inst, "prov": r.prov, "deps": r.deps} for r in rels]}
        tags[p] = sorted(registry.git_tags(registry.repo_url(pack)))
        print(f"[{n}/{len(pkgs)}] {p}: {len(rels)} releases, {len(tags[p])} git tags")
    (OUT / "data.json").write_text(json.dumps(data), encoding="utf-8")
    (OUT / "tags.json").write_text(json.dumps(tags), encoding="utf-8")
    print("saved to", OUT)

if __name__ == "__main__":
    main()