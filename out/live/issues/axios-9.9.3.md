# [DriftGuard] TIER 3: axios@9.9.3 (score 85)

**Package:** `axios@9.9.3`  
**Published:** 2026-04-20T03:12:00.000Z by `new-account`  
**Score:** 85 (TIER 3)

| Weight | Signal | Reason |
|---|---|---|
| +35 | Install script added | None of the last five releases ran install-time scripts; this one does. |
| +25 | New publisher | 'new-account' has never published this package before. |
| +15 | New dependency | evil-a, evil-b not declared by the last five releases. |
| +10 | Unusual publish hour | Hour 03:00 UTC is outside this package's usual publishing hours. |

**Recommended action:** HIGH CONFIDENCE. Proposed: block this release in CI/CD and open a rollback PR to the last known-good version. A human must approve; nothing is merged automatically.

**Last known-good version:** `1.15.0`

_DriftGuard proposes; a human decides. Nothing is changed automatically._
