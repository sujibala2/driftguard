"""Download the real release histories and Git tags that the simulation replays (3 packages)."""
import json
from pathlib import Path
from . import registry

PKGS = ["axios", "debug", "@ctrl/tinycolor"]
OUT = Path(__file__).resolve().parents[1] / "data" / "snapshot"

def main():
    OUT.mkdir(parents=True, exist_ok=True)
    data, tags = {}, {}
    for p in PKGS:
        pack = registry.fetch_packument(p)
        rels = registry.to_releases(pack, None, p)
        data[p] = {"repo": (pack.get("repository") or {}).get("url") if isinstance(pack.get("repository"), dict) else pack.get("repository"),
                   "time": {k: v for k, v in pack.get("time", {}).items() if k not in ("created", "modified")},
                   "rows": [{"v": r.v, "t": r.t, "pub": r.pub, "inst": r.inst, "prov": r.prov, "deps": r.deps} for r in rels]}
        tags[p] = sorted(registry.git_tags(registry.repo_url(pack)))
        print(f"{p}: {len(rels)} releases, {len(tags[p])} git tags")
    (OUT / "data.json").write_text(json.dumps(data), encoding="utf-8")
    (OUT / "tags.json").write_text(json.dumps(tags), encoding="utf-8")
    print("saved to", OUT)

if __name__ == "__main__":
    main()