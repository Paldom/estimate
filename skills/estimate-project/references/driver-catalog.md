# Driver catalog

108 driver metrics that describe what code alone cannot show: product surface, data
contracts, governance, delivery process, uncertainty. They are keys for project
records and for comparing projects. They are **not** inputs to the effort
arithmetic, which uses scope units and the nine factors only.

**Contents:** [How to use](#how-to-use) · [UI](#ui-19) · [Data](#data-23) ·
[Modelling](#modelling-10) · [Governance](#governance-17) · [AI](#ai-6) ·
[Process](#process-18) · [Deployment](#deployment-8) · [Uncertainty](#uncertainty-7)

## How to use

Record a driver when a document or a person supports it, with its source. "Size"
drivers add work roughly per unit and are the raw material for line items. "Risk"
drivers add no fixed amount: name them as risks in the report.

## UI (19)

| Key | Counts | Kind |
|---|---|---|
| `ui_nav_linked_pages` | routes reachable from navigation; a gap to routed pages means legacy routes | size |
| `ui_kpi_tile_components`, `ui_kpi_instances` | distinct KPI tiles; tile renders across pages and scopes | size |
| `ui_chart_builders`, `ui_chart_types`, `ui_chart_libraries` | chart builders; distinct chart kinds; charting libraries (a second one costs theming) | size |
| `ui_chart_map_rows` | rows in a chart-to-data map, a proxy before code exists | size |
| `ui_table_components`, `ui_table_columns` | table or grid components; columns across them | size |
| `ui_global_filters`, `ui_page_selectors` | filters persisting across pages; local selectors and tabs | size |
| `ui_drill_levels` | geography or organisation levels that can be drilled; multiplies KPI and chart work | size |
| `ui_persona_variants` | personas or roles that change what is visible | size |
| `ui_overlay_components` | dialogs, drawers and popovers, more when they carry their own data | size |
| `ui_design_rebases` | full re-layouts onto a new design drop; estimate each as its own work item | size |
| `ui_primitive_files`, `ui_unused_template_files` | vendored UI primitives; template files never imported | size |
| `ui_display_rules` | display-name transforms applied everywhere | size |
| `ui_accessibility_standard` | a formal breakpoint or accessibility standard is required | size |

## Data (23)

| Key | Counts | Kind |
|---|---|---|
| `data_source_objects` | upstream tables, views or materialized views depended on | size |
| `data_serving_tables`, `data_stable_views`, `data_serving_columns` | serving-layer tables, views read instead of tables, columns | size |
| `data_lineage_rows` | rows in a column-to-UI registry kept in sync by hand | size |
| `data_largest_source_rows` | order of magnitude of the biggest source; drives sync design, not UI | size |
| `data_gap_fed_surfaces` | screens whose source does not exist yet | risk |
| `data_app_side_joins` | joins done in the app rather than in SQL | size |
| `data_snapshot_only_sources` | sources where incremental sync is impossible | risk |
| `data_freshness_tiers`, `data_source_lag_weeks` | refresh cadences shown to users; lag of the slowest source | size |
| `data_dedup_rules` | rules choosing one row among duplicates; each needs a root-cause check | size |
| `data_geo_levels`, `data_business_units`, `data_products` | levels, units and products modelled | size |
| `data_mock_fixture_lines` | size of mock data; cheap to make, costly at every cut-over | risk |
| `data_environments_touched`, `data_pending_promotions` | catalogs or stages read or written; objects not yet in the target | size |
| `data_blocked_queries` | queries refused by permissions or timeouts during discovery | risk |
| `data_open_gates` | items waiting on another team's data at a given point | risk |
| `data_contract_change_events` | changes to a shared table or API shape after first use | risk |
| `data_type_mapping_sites` | places where the driver's type conversion had to be corrected | size |
| `data_mock_real_dual_paths` | endpoints or modules kept in both a mock and a real form | size |

## Modelling (10)

| Key | Counts | Kind |
|---|---|---|
| `mod_kpis` | KPIs the product declares | size |
| `mod_app_side_calcs` | metrics computed in the client; the usual hidden cost | size |
| `mod_locked_calc_rules` | calculation rules corrected against live data | size |
| `mod_grains`, `mod_rolling_windows` | distinct grains; distinct time windows | size |
| `mod_denominator_rules`, `mod_floors_caps`, `mod_format_rules` | exclusion rules, clamps, unit and rounding rules | size |
| `mod_forecast_modelling` | projections or goals are modelled | size |
| `mod_derived_metric_share` | share of displayed numbers that are derived, not stored | risk |

## Governance (17)

| Key | Counts | Kind |
|---|---|---|
| `gov_review_rounds` | formal design or schema reviews | size |
| `gov_findings_critical`, `gov_findings_high`, `gov_findings_medium`, `gov_findings_low` | review findings by severity; a critical one usually changes a contract | size |
| `gov_decision_log_entries` | recorded decisions; costly when one reopens a table | size |
| `gov_open_gap_items`, `gov_risk_register_items` | open questions with an owner; known risks | risk |
| `gov_signoffs`, `gov_signoff_resets` | signed-off objects; sign-offs invalidated by later changes | size |
| `gov_accepted_evidence_gaps` | gaps accepted so the process could close | risk |
| `gov_verdict_changes` | changes of the review verdict across rounds; many means scope is moving | risk |
| `gov_claims_disproved` | spec or proposal claims refuted by a live check | size |
| `gov_lineage_gaps` | columns or UI elements without a lineage link | size |
| `gov_duplicated_schema_homes` | copies of one schema kept in parity by hand | size |
| `gov_access_patterns` | screens with documented filters, sorts and freshness | size |
| `gov_privacy_questions` | open questions on personal data or row-level access | risk |

## AI (6)

| Key | Counts | Kind |
|---|---|---|
| `ai_generated_surfaces` | surfaces whose text is generated | size |
| `ai_text_live` | the text is generated live, not pre-written | size |
| `ai_card_fields` | fields per AI output record | size |
| `ai_generation_jobs` | scheduled generation jobs with their data grants | size |
| `ai_evaluation_gate` | output quality is checked before it is shown | size |
| `ai_per_page_summaries` | AI text on more than one page; the usual next request | risk |

## Process (18)

| Key | Counts | Kind |
|---|---|---|
| `prc_calendar_span_days`, `prc_active_days`, `prc_longest_idle_days` | elapsed days, days with work, longest gap; elapsed time is not effort | size |
| `prc_team_roles` | distinct roles touching the work; each adds coordination | size |
| `prc_cross_team_prs` | pull requests on a repository another team owns | size |
| `prc_change_requests_after_signoff`, `prc_cosmetic_change_share` | requests after sign-off; the share that is cosmetic | risk |
| `prc_deferred_items`, `prc_scope_cuts` | items moved past delivery; items removed from scope | size |
| `prc_phase_docs`, `prc_training_artifacts` | phase documents; tutorials, videos, screencasts | size |
| `prc_feedback_rounds` | structured feedback events; each reshapes screens | size |
| `prc_recurring_stakeholders` | recurring meeting participants; five or more slows decisions | size |
| `prc_open_metric_definitions` | headline numbers with a contested definition | risk |
| `prc_requirement_count` | requirements or acceptance items in the scope document | size |
| `prc_plan_slip_factor` | actual build duration over planned | risk |
| `prc_post_uat_rework_share` | build effort after UAT over total | risk |
| `prc_uncommitted_work_weeks` | weeks with work outside version control | risk |

## Deployment (8)

| Key | Counts | Kind |
|---|---|---|
| `dep_deploy_targets` | runtimes and stores that must be deployed or configured | size |
| `dep_redeploys`, `dep_blocked_deploys` | deploys after the first; deploys stopped by auth, quota or tooling | risk |
| `dep_auth_flows` | distinct identity mechanisms; three or more is a workstream | size |
| `dep_manual_deploy_steps` | steps a person must run | size |
| `dep_deploy_disable_events` | times deploys were switched off | risk |
| `dep_managed_tier_changes` | tier or product migrations mid-build | size |
| `dep_handrolled_infra_lines` | custom auth or connection code where a managed library exists | size |

## Uncertainty (7)

| Key | Counts | Kind |
|---|---|---|
| `unc_synthetic_share` | share of modules or screens built on mock or generated data | risk |
| `unc_unverified_claims`, `unc_evidence_gaps` | spec claims not yet checked against data; items that cannot be verified | risk |
| `unc_ownerless_questions` | open questions with no owner | risk |
| `unc_design_still_iterating` | a stakeholder says the design is still changing | risk |
| `unc_signed_scope` | a signed scope exists | risk |
| `unc_cost_of_run_unknowns` | unknown compute or latency budgets; tuning appears late | risk |
