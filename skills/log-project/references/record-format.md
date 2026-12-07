# Project record format

One JSON file per project, `estimation/records/<record_id>.json`, checked by
`scripts/record.py validate`. Enumerations and the metric key list come from
`assets/contract.json`.

**Contents:** [Fields](#fields) · [Effort methods](#effort-methods) ·
[Factors](#factors) · [Metrics](#metrics) · [Anonymization](#anonymization) ·
[What the validator checks](#what-the-validator-checks) · [Example](#example)

## Fields

| Field | Required | Meaning |
|---|---|---|
| `schema_version` | yes | `1` |
| `contract_version` | yes | contract the numbers were made under; a record under another version is kept but never used for calibration |
| `record_id` | yes | `proj-NNNN`; equals the file name. No dates, no names |
| `parent_id` | no | set when the record is a sub-phase or component of another record. It then adds detail but never counts as a project of its own |
| `anonymized` | yes | must be `true`; the author sets it once the scan reports no other error |
| `status` | yes | `delivered` when the effort covers the whole measured scope, `in_flight` otherwise |
| `archetype` | yes | one generic line: "internal analytics app, prototype to pilot" |
| `project_type` | no | tags: `data-app`, `dashboard`, `integration`, `migration` … |
| `stack` | yes | list of generic technology names: `["react", "postgres", "managed lakehouse platform"]` |
| `has_tests` | no | whether automated tests existed |
| `metrics` | yes | key → `{value, source, rule?}`; see [Metrics](#metrics) |
| `scores` | no | `scope_units`, `aci`, `category`, `confidence` copied from the profile |
| `measurement` | no | analyzer name and version, whether scope counts were reviewed |
| `timeline` | no | rows of `{phase, week_start, week_end, key_events, evidence[]}` in relative weeks: `W1` is the build kickoff week, discovery is `W0` and below |
| `effort` | yes | see [Effort methods](#effort-methods) |
| `factors` | no | which estimation factors applied: name → count; see [Factors](#factors) |
| `team` | no | `build_fte_avg`, `roles` (role types only), `client_recurring_participants` |
| `plan` | no | `planned_working_days`, `actual_working_days` |
| `drivers` | no | `blew_up`: `{driver, phases[], evidence, estimated_cost_mandays}` ranked by cost; `cheap`: list of things that cost less than expected |
| `deferrals` | no | counts by kind: `not_live`, `live_but_narrower`, `out_of_scope`, `known_issues` |
| `confidence` | yes | `metrics` and `effort`, each `high`, `medium` or `low`, plus `reasons[]` |
| `caveats` | yes | list of honest limits; empty when there are none |

Phases: `discovery`, `prototype`, `data_platform`, `build`, `feedback`, `uat`,
`cicd`, `rework`, `handover`. Evidence types: `git_history`, `plan_doc`,
`scope_doc`, `transcript`, `meeting_notes`, `prototype_repo`, `status_artifact`,
`measured_metric`, `timesheet`.

## Effort methods

`effort` holds `unit` (`mandays`), `method`, `actuals_available`,
`total_mandays` as `{p50, low, high}`, `phases[]` as `{name, p50, low, high, basis}`,
and `covers` (what the number includes: "build side only, client time excluded").

| `method` | Use when | `actuals_available` | Counts for calibration |
|---|---|---|---|
| `timesheet` | every phase total comes from recorded hours or days | `true` | yes, if delivered |
| `mixed` | some phases come from a timesheet, others are filled in | `true` | no |
| `reconstructed_from_artifacts` | rebuilt from elapsed weeks, team size, commits or notes | `false` | no |
| `estimated` | somebody's figure, no artifacts behind it | `false` | no |
| `not_recorded` | nothing is known; `total_mandays` is `null` | `false` | no |

For a timesheet, set `low`, `p50` and `high` to the same recorded total; the phase
totals must add up to it, or the record fails validation. For a reconstruction,
give the range the evidence supports and say in `basis` how each number was derived.

A record counts for calibration only when all of this holds: method `timesheet`,
status `delivered`, no `parent_id`, this contract version. An in-flight project's
timesheet covers part of the scope, so its rate would be too low. A record that
does not count is still useful for comparison, and saying which is which is the
point of these fields.

## Factors

What actually applied on the project. A count of `0` means "checked, and it did
not apply"; a factor left out means "unknown". The estimate treats the two
differently, so do not write `0` for something nobody checked.

| Factor | Count | Applied when |
|---|---|---|
| `data_dependency` | number | major data dependencies owned by another team gated screens or features |
| `contested_definitions` | 0 or 1 | three or more headline metric definitions were still disputed at kickoff |
| `no_test_gate` | 0 or 1 | no automated test gate; UAT was the regression plan |
| `extra_ci_system` | number | CI systems beyond the first |
| `extra_environment` | number | deployment environments beyond three |
| `monolithic_routes` | 0 or 1 | one route module held most routes, or a mock API was kept in lockstep with the real one |
| `platform_change` | number | platform tier or auth model changes made mid-build |
| `type_mapping_audit` | 0 or 1 | the data driver returned numerics or dates in a shape the app had to convert everywhere |
| `large_ui_component` | number | UI components with cyclomatic complexity over 50 that had to change |

`record.py new` fills in the ones a measured profile settles: extra CI systems,
extra environments, large UI components, the test gate, and route concentration.

## Metrics

`metrics` maps a key to `{value, source, rule?}`.

- `source`: `measured` (an analyzer), `counted_from_artifacts` (counted by a stated
  rule from code or documents), `estimated`, or `stated` (somebody said so; add the
  `rule`).
- The measured keys are copied from `estimation/metrics.json` by `record.py new`.
- Driver keys describe what code cannot show. Their names are listed per group in
  `assets/contract.json` under `metric_groups` (`ui`, `data_drivers`, `modelling`,
  `governance`, `ai`, `process`, `deployment`, `uncertainty`). Record the ones the
  project's documents support; leave the rest out. The ones that most often
  explained effort on the reference projects:

| Key | Count of |
|---|---|
| `prc_feedback_rounds` | structured feedback events: sessions, UAT days, review note sets |
| `prc_change_requests_after_signoff`, `prc_cosmetic_change_share` | requests received after sign-off, and the share that were cosmetic |
| `prc_open_metric_definitions` | headline numbers whose definition was contested or revised |
| `prc_plan_slip_factor` | actual build duration over planned duration |
| `prc_post_uat_rework_share` | build effort after UAT over total effort |
| `prc_uncommitted_work_weeks` | weeks where work happened outside version control |
| `data_gap_fed_surfaces`, `data_open_gates` | screens whose source did not exist yet; items still waiting on another team at the end |
| `data_mock_real_dual_paths` | endpoints or modules kept in both a mock and a real form |
| `mod_kpis`, `mod_app_side_calcs` | KPIs declared; calculations done in the app rather than the serving layer |
| `gov_review_rounds`, `gov_findings_critical`, `gov_signoff_resets` | formal reviews, critical findings, sign-offs invalidated by later changes |
| `gov_claims_disproved` | proposal or spec claims refuted by a check against live data |
| `ui_design_rebases`, `ui_drill_levels`, `ui_global_filters` | full re-layouts onto a new design; drill levels; filters that persist across pages |
| `ai_generated_surfaces`, `ai_text_live` | AI-generated surfaces, and whether the text was live or pre-written |
| `dep_blocked_deploys`, `dep_auth_flows` | deploys stopped by auth, quota or tooling; distinct identity mechanisms |
| `unc_signed_scope`, `unc_design_still_iterating` | whether a signed scope existed; whether the design was still changing |

A key outside the contract is kept and reported as a warning. It is never used in
a comparison.

## Anonymization

Write the record anonymized from the first draft; do not rely on a clean-up pass.

- Codes and generic descriptions only. No client, company, product, brand, person,
  system, environment, repository or workspace name. "Role: data engineer", never
  a name.
- Relative weeks, never calendar dates. No year.
- No URL, host name, e-mail address, file path, ticket key or handle.
- Counts, not business values: "3 business units", not their revenue.
- Keep the forbidden-terms list (one term per line: every client, product, person,
  system and environment name of the engagement) in a file outside version
  control, and extend it with each engagement.

The scan is a tripwire. It finds listed terms, also when spaced, hyphenated,
differently cased or written in full-width and other compatibility characters. It
finds dates, e-mail addresses, URLs and home paths. It warns on years, host names,
handles, ticket keys, file names, and words that mix Latin with Cyrillic or Greek
letters. It does not see through a term spelled with letters borrowed from another
alphabet, it cannot recognise a person's name or a nickname nobody listed, and a
metric vector with a stack description can identify an engagement to someone who
worked on it. Whether a record leaves the team is the owner's call, not the
validator's.

## What the validator checks

Errors (exit code 1): missing or mistyped required fields; `record_id` not matching
the file name; `anonymized` not `true`; an unknown status, phase, evidence type,
source, method, factor or deferral kind; weeks not in `W<n>` form or out of order;
`actuals_available` inconsistent with `method`; `low <= p50 <= high` violated;
timesheet phase totals that do not add up to the total; a forbidden term, date,
e-mail address, URL or home path anywhere in the text.

Warnings: another `contract_version`; metric keys outside the contract; a stated
value without its rule; phase totals of a non-timesheet record that do not add up;
unreviewed scope counts; a year, host name, handle, ticket key, file name or
mixed-alphabet word.

It needs `--terms <file>`, or `--no-terms` as an explicit statement that there is
no list. It ends each record with whether it counts for calibration, and why not.

## Example

```json
{
  "schema_version": 1,
  "contract_version": "1",
  "record_id": "proj-0012",
  "parent_id": null,
  "anonymized": true,
  "status": "delivered",
  "archetype": "internal operations dashboard, rebuild",
  "stack": ["react", "node", "postgres"],
  "metrics": {
    "production_sloc": {"value": 9400, "source": "measured"},
    "external_integration_count": {"value": 2, "source": "stated", "rule": "SaaS called by production code"},
    "prc_feedback_rounds": {"value": 3, "source": "counted_from_artifacts"}
  },
  "scores": {"scope_units": 118.5, "aci": 33.9, "category": "Simple", "confidence": 85},
  "timeline": [
    {"phase": "build", "week_start": "W1", "week_end": "W5", "key_events": "core views, two demos", "evidence": ["git_history"]}
  ],
  "effort": {
    "unit": "mandays",
    "method": "timesheet",
    "actuals_available": true,
    "total_mandays": {"p50": 74, "low": 74, "high": 74},
    "phases": [{"name": "build", "p50": 74, "low": 74, "high": 74, "basis": "timesheet export"}],
    "covers": "build side only"
  },
  "factors": {"data_dependency": 1, "no_test_gate": 0},
  "confidence": {"metrics": "high", "effort": "high", "reasons": ["timesheet export"]},
  "caveats": []
}
```
