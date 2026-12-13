# DriftGuard

Detects compromised npm package releases by comparing each release with the publishing history of its own package.

## How it works
Eight signals (new publisher, publisher differs, CI/CD bypass, missing provenance, install script added,
new dependency, unusual publish hour, no matching Git tag) are added into a score:
Tier 1 (1-39) log only, Tier 2 (40-69) alert with a recommendation, Tier 3 (70+) proposed block and rollback.
A human always approves; nothing is merged automatically.

## Run
    pip install -r requirements.txt
    python -m driftguard.snapshot        # data for the simulation
    python -m driftguard.simulate        # live simulation with replayed incidents
    python -m driftguard.report          # HTML report in out/report.html
    python -m driftguard.evaluate        # evaluation on data/eval
    python -m unittest tests.test_engine -v

## CI/CD (GitHub Actions)
- driftguard-watch: polls the npm registry every 30 minutes for the packages in config/watchlist.txt
- driftguard-gate: fails a pull request that moves a dependency to a suspicious or missing version
- driftguard-simulation: runs the live simulation and uploads its output
- driftguard-tests: runs the unit tests

## Results (28 packages, 2,900 clean releases, 6 rebuilt incident releases)
Alerts on clean releases: 16 (0.55%) versus 604 (20.8%) for a publisher-only rule.
Incident releases alerted: 5 of 6 (debug 4.4.2 stayed in Tier 1).
The incident releases are rebuilt from documented attributes, not collected live.
