# Changelog

All notable changes to this repository's skills are documented here.
Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
versioning: [SemVer](https://semver.org) on the plugin manifest
(breaking skill-interface change → major, new skill → minor, fix → patch).

## [Unreleased]

## [0.1.0] - 2026-12-07

### Added
- Repository scaffolded from the skills template.
- `estimate-project`: one skill for the estimation job. A bundled stdlib analyzer
  measures a codebase (82 metrics: size, cyclomatic complexity, import graph, scope
  counts with evidence, delivery history) and computes scope units and the App
  Complexity Index, withholding the index when coverage is too low. A second script
  ranks logged records by per-group similarity and names the reference class. A
  third turns scope units and logged projects into a manday planning range with
  evidenced risk factors, a tier label, a rework reserve and a separate check of a
  stated plan. Ships three anonymized reference records.
- `log-project`: scaffolds, totals and validates one anonymized JSON record per
  delivered project, with an anonymization scan and an explicit effort method.
- `assets/contract.json`, one shared contract copied into both skills, and
  `scripts/test_skills.py`, which fails when the copies, the bundled scripts or the
  references drift apart.
- README as a landing page: a one-line flow, what you get, a quick start with a
  mocked terminal demo (`docs/demo/demo.json` is its storyboard), the measured
  results as tables, and the limits.
