"""Unit tests for the DriftGuard engine, rollback pinning and gate helpers."""
import unittest
from driftguard.engine import (ACTIONS, WEIGHTS, Release, evaluate, last_known_good, tier_of)
from driftguard.gate import exact
from driftguard.rollback import pin_manifest, pin_text
from driftguard import project

def history(n=12, pub="GitHub Actions", prov=1, tag=1, inst=0, deps=("a", "b")):
    return [Release(f"1.0.{i}", f"2026-01-{i+1:02d}T18:00:00.000Z", pub, inst, prov, list(deps), tag) for i in range(n)]

def sc(rel, grace=False):
    h = history() + [rel]
    return evaluate(h, len(h) - 1, grace_active=grace)

class EngineTests(unittest.TestCase):
    def test_normal_release_is_clean(self):
        r = sc(Release("1.0.99", "2026-02-01T18:00:00.000Z", "GitHub Actions", 0, 1, ["a", "b"], 1))
        self.assertEqual((r.score, r.tier), (0, 0))

    def test_full_hijack_pattern_reaches_tier_3(self):
        r = sc(Release("9.9.9", "2026-02-01T03:00:00.000Z", "new-account", 1, 0, ["a", "b", "x", "y"], 0))
        keys = {k for k, _, _ in r.signals}
        expected = set(WEIGHTS) - {"publisher_differs"}      # a new publisher replaces "differs from usual"
        self.assertEqual(keys, expected)
        self.assertEqual(r.score, sum(WEIGHTS[k] for k in expected))
        self.assertEqual(r.tier, 3)

    def test_new_publisher_and_differs_are_exclusive(self):
        r = sc(Release("1.0.99", "2026-02-01T18:00:00.000Z", "someone", 0, 1, ["a", "b"], 1))
        keys = {k for k, _, _ in r.signals}
        self.assertIn("new_publisher", keys); self.assertNotIn("publisher_differs", keys)

    def test_ci_bypass_is_direction_aware(self):
        h = history(pub="alice", prov=0)                       # package that never used a pipeline
        h.append(Release("2.0.0", "2026-02-01T18:00:00.000Z", "GitHub Actions", 0, 0, ["a", "b"], 1))
        keys = {k for k, _, _ in evaluate(h, len(h) - 1).signals}
        self.assertNotIn("ci_bypass", keys)

    def test_grace_period_suppresses_missing_tag(self):
        rel = Release("1.0.99", "2026-02-01T18:00:00.000Z", "GitHub Actions", 0, 1, ["a", "b"], 0)
        self.assertIn("no_git_tag", {k for k, _, _ in sc(rel).signals})
        self.assertNotIn("no_git_tag", {k for k, _, _ in sc(rel, grace=True).signals})

    def test_unknown_tag_never_fires(self):
        rel = Release("1.0.99", "2026-02-01T18:00:00.000Z", "GitHub Actions", 0, 1, ["a", "b"], None)
        self.assertNotIn("no_git_tag", {k for k, _, _ in sc(rel).signals})

    def test_tier_boundaries(self):
        self.assertEqual([tier_of(s) for s in (0, 1, 39, 40, 69, 70, 200)], [0, 1, 1, 2, 2, 3, 3])
        self.assertEqual(set(ACTIONS), {0, 1, 2, 3})

    def test_last_known_good_skips_flagged_release(self):
        h = history() + [Release("2.0.0", "2026-02-01T03:00:00.000Z", "bad", 1, 0, ["a", "b", "x"], 0)]
        self.assertEqual(last_known_good(h, len(h) - 1), "1.0.11")

class HelperTests(unittest.TestCase):
    def test_pin_text(self):
        new, n = pin_text('{"axios": "^1.14.1", "debug": "4.4.1"}', "axios", "1.14.1", "1.14.0")
        self.assertEqual(n, 1); self.assertIn('"axios": "1.14.0"', new); self.assertIn('"debug": "4.4.1"', new)
        self.assertEqual(pin_text('{"axios": "1.2.0"}', "axios", "1.14.1", "1.14.0")[1], 0)
    def test_pin_manifest_direct_dependency(self):
        new, mode = pin_manifest('{\n  "dependencies": {\n    "axios": "^1.14.1"\n  }\n}\n', "axios", "1.14.1", "1.14.0")
        self.assertEqual(mode, "dependency"); self.assertIn('"axios": "1.14.0"', new); self.assertTrue(new.endswith("\n"))

    def test_pin_manifest_transitive_uses_override_only_if_in_lock(self):
        text = '{"dependencies": {"a": "1.0.0"}}'
        self.assertEqual(pin_manifest(text, "plain-crypto-js", "4.2.1", "4.2.0", in_lock=False)[1], None)
        new, mode = pin_manifest(text, "plain-crypto-js", "4.2.1", "4.2.0", in_lock=True)
        self.assertEqual(mode, "override"); self.assertIn('"overrides"', new)

    def test_lock_parsing_v3_and_v1(self):
        v3 = '{"lockfileVersion":3,"packages":{"":{},"node_modules/a":{"version":"1.0.0","resolved":"https://registry.npmjs.org/a/-/a-1.0.0.tgz"},"node_modules/a/node_modules/b":{"version":"2.0.0"},"node_modules/g":{"version":"1.0.0","resolved":"git+https://x/y.git"}}}'
        self.assertEqual(project.lock_pairs(v3), {("a", "1.0.0"), ("b", "2.0.0")})
        v1 = '{"lockfileVersion":1,"dependencies":{"a":{"version":"1.0.0","dependencies":{"b":{"version":"2.0.0"}}}}}'
        self.assertEqual(project.lock_pairs(v1), {("a", "1.0.0"), ("b", "2.0.0")})

    def test_exact_version_parsing(self):
        self.assertEqual(exact("^1.14.0"), "1.14.0"); self.assertEqual(exact("1.14.0"), "1.14.0")
        self.assertIsNone(exact(">=1.0.0 <2")); self.assertIsNone(exact("latest"))

if __name__ == "__main__":
    unittest.main()