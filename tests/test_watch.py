"""The watcher must deliver each alert once, even when the tag check changes the score after the grace period."""
import unittest
from unittest import mock
from driftguard import watch
from driftguard.engine import MIN_HISTORY

def pack_with(extra_versions):
    versions, times = {}, {}
    for i in range(MIN_HISTORY + 4):
        v = f"1.0.{i}"
        versions[v] = {"_npmUser": {"name": "GitHub Actions"}, "dist": {"attestations": {"u": 1}}, "dependencies": {"a": "*"}, "scripts": {}}
        times[v] = f"2026-01-{i+1:02d}T18:00:00.000Z"
    for v, (pub, inst, t) in extra_versions.items():
        versions[v] = {"_npmUser": {"name": pub}, "dist": {}, "dependencies": {"a": "*"}, "scripts": {"postinstall": "x"} if inst else {}}
        times[v] = t
    return {"name": "pkg", "versions": versions, "time": times, "repository": {"url": "git+https://github.com/o/pkg.git"}}

class WatchTests(unittest.TestCase):
    def test_alert_is_delivered_once_across_the_grace_period(self):
        tags = {f"v1.0.{i}" for i in range(MIN_HISTORY + 4)}
        state, delivered, shown = {}, [], []
        def on_event(ev, kind):
            shown.append((kind, ev["tier"]))
            if watch.should_deliver(ev, kind):
                delivered.append((kind, ev["tier"]))
        tags_fn = lambda pkg, pack: tags
        with mock.patch("driftguard.watch.registry.fetch_packument") as fp:
            fp.return_value = pack_with({})
            watch.run_once(["pkg"], None, state, 0, 100, tags_fn, on_event, lambda m: None)          # baseline
            fp.return_value = pack_with({"2.0.0": ("mallory", 1, "2026-02-01T03:00:00.000Z")})       # hijacked release appears
            watch.run_once(["pkg"], None, state, 10, 100, tags_fn, on_event, lambda m: None)         # inside the grace period
            watch.run_once(["pkg"], None, state, 500, 100, tags_fn, on_event, lambda m: None)        # after the grace period
            watch.run_once(["pkg"], None, state, 900, 100, tags_fn, on_event, lambda m: None)        # later polls stay quiet
        self.assertEqual([k for k, _ in shown], ["alert", "final"])
        self.assertEqual(len(delivered), 1, delivered)

    def test_clean_release_is_only_logged(self):
        tags = {f"v1.0.{i}" for i in range(MIN_HISTORY + 4)} | {"v1.0.99"}
        delivered = []
        with mock.patch("driftguard.watch.registry.fetch_packument") as fp:
            state = {}
            fp.return_value = pack_with({})
            watch.run_once(["pkg"], None, state, 0, 100, lambda p, k: tags, lambda e, k: None, lambda m: None)
            clean = {"1.0.99": ("GitHub Actions", 0, "2026-02-01T18:00:00.000Z")}
            fp.return_value = pack_with(clean)
            fp.return_value["versions"]["1.0.99"]["dist"] = {"attestations": {"u": 1}}
            watch.run_once(["pkg"], None, state, 10, 100, lambda p, k: tags, lambda e, k: delivered.append((k, e["tier"])) if watch.should_deliver(e, k) else None, lambda m: None)
            watch.run_once(["pkg"], None, state, 500, 100, lambda p, k: tags, lambda e, k: delivered.append((k, e["tier"])) if watch.should_deliver(e, k) else None, lambda m: None)
        self.assertTrue(all(t < 2 for _, t in delivered))

if __name__ == "__main__":
    unittest.main()