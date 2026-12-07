# Metrics catalog

Every metric `scripts/measure.py` writes to `estimation/metrics.json`, with the rule
behind it. 82 keys in 10 groups; the key list itself lives in `assets/contract.json`.

**Contents:** [Conventions](#conventions) · [Size](#size-13) ·
[Control flow](#control-flow-11) · [Architecture](#architecture-14) ·
[Scope](#scope-15) · [Maintainability](#maintainability-5) · [Data](#data-2) ·
[Platform](#platform-6) · [Delivery](#delivery-7) · [Gates](#gates-5) ·
[Bookkeeping](#bookkeeping-4) · [Pitfalls](#pitfalls)

## Conventions

- **SLOC**: lines that are not blank once comments are removed. Python docstrings
  count as comments. A code line with a trailing comment is code.
- **Production**: a file in a programming language (SQL and shell included) that is
  not on a test path and not excluded. **Markup and config** (CSS, HTML, YAML, JSON,
  TOML, Markdown, Dockerfile, Prisma, GraphQL, Protobuf) are counted separately.
- **Test path**: `test/`, `tests/`, `__tests__/`, `__mocks__/`, `spec/`, `e2e/`,
  `cypress/`, `playwright/`, or a file named `test_*.py`, `*_test.*`, `*.test.*`,
  `*.spec.*`, `*Test.java` and the like.
- **Excluded**: `node_modules`, `vendor`, `third_party`, `dist`, `build`, `out`,
  `target`, `coverage`, virtualenvs, the `estimation/` folder, lockfiles, minified
  and bundled files, source maps, `.d.ts`, protobuf output, any file whose first
  lines say it is generated, any file over 1 MB, everything git ignores, and
  dot-directories (CI configuration is read by name only).
- **Never opened**: `.env` files other than templates, and key material.
- **Percentiles** are nearest-rank, with no interpolation.
- A number is comparable only with numbers made by the same analyzer under the same
  `contract_version`. Change the tool or a rule and the history has to be re-measured.

## Size (13)

| Key | Rule |
|---|---|
| `total_sloc` | production + test + markup/config SLOC |
| `production_sloc` | SLOC of production files. Log-scaled input of the code-size score |
| `test_sloc` | SLOC of test files |
| `markup_config_sloc` | SLOC of markup and config files |
| `source_file_count` | production files. Log-scaled input of the code-size score |
| `test_file_count` | test files |
| `language_count` | production languages holding at least 1% of production SLOC; TS and TSX are one language, JS and JSX one |
| `average_file_sloc`, `p95_file_sloc`, `max_file_sloc` | distribution of production file sizes |
| `large_file_count`, `large_file_pct` | production files over 500 SLOC, and their share of files |
| `markup_config_sloc_share` | markup/config SLOC over total SLOC; a high share means effort sits in manifests |

## Control flow (11)

Cyclomatic complexity (CC) per function: `1 + decision points`.

- **Python** is parsed with `ast`. Decision points: `if`/`elif`, `for`, `while`,
  `except`, a conditional expression, each extra operand of `and`/`or`, each `for`
  and each `if` of a comprehension, each `case` of a `match`.
- **Brace languages** are scanned with a regex scanner: an approximation, validated
  against a parser for JavaScript and TypeScript only (`references/scoring.md`).
  Decision points: `if`, `for`, `while`, `case`, `catch`, `&&`, `||`, `??`, and a ternary
  written with spaces around `?`. Not counted: optional chaining, default parameter
  values, `do` (its `while` counts once), `default`.
- **A function** is a named function, a method, or any function expression or arrow
  with a braced body. An arrow whose body is a bare expression is not a function.
  A nested function is its own function; its branches do not count for the parent.
- Scanned: TypeScript, JavaScript, Java, C#, C, C++, Dart, Groovy, Go, Rust, Swift,
  Kotlin, PHP, Scala. Not analysed: Ruby, shell, SQL, Vue, Svelte, Objective-C and
  the rest — their share shows up in `control_flow_coverage`.

| Key | Rule |
|---|---|
| `function_count` | functions found |
| `avg_cyclomatic`, `median_cyclomatic`, `p90_cyclomatic`, `p95_cyclomatic`, `max_cyclomatic` | CC distribution; average, p95 and max feed the control-flow score |
| `functions_cc_gt_10`, `functions_cc_gt_20`, `functions_cc_gt_50` | functions above each threshold |
| `function_pct_cc_gt_10` | share of functions with CC over 10; feeds the control-flow score |
| `ui_components_cc_gt_50` | functions with CC over 50 in `.tsx`/`.jsx` files; candidates for the large-component line of an estimate, to be confirmed by reading them |

## Architecture (14)

A module is one production file in TypeScript, JavaScript, Vue, Svelte or Python.
An edge is a first-party import that resolves to another module: relative paths,
`tsconfig`/`jsconfig` path aliases, `@/` and `~/`; for Python, absolute names looked
up from the importer's folder, its ancestors and `src/`, plus relative imports.
`import type` and `export type` are skipped, because they vanish at compile time.

| Key | Rule |
|---|---|
| `module_count`, `import_edge_count` | nodes and edges of the graph |
| `import_edges_per_module` | edges over modules; feeds the architecture score |
| `p95_module_fanout`, `max_module_fanout` | outgoing edges per module; p95 feeds the score |
| `p95_module_fanin`, `max_module_fanin` | incoming edges per module |
| `circular_dependency_count` | strongly connected components with more than one module (Tarjan) |
| `cycles_per_module` | cycles over modules; feeds the score |
| `strongly_connected_component_count` | all components, single modules included |
| `largest_scc_size`, `largest_scc_pct` | biggest cycle, and its share of modules; the share feeds the score |
| `modules_in_cycles` | modules inside any cycle |
| `route_module_concentration` | share of route registrations held by the file with the most; above 0.5 one file serializes feature work |

## Scope (15)

Each count is a heuristic with a stated rule and `file:line` evidence in the
profile. `scope_units` is the weighted sum.

| Key | Weight | Counted |
|---|---|---|
| `api_route_count` | 1 | distinct (file, method, path) route registrations in production code: Express-style `app.get('/x')`, FastAPI/Flask decorators, Django `path()`, Spring and JAX-RS mappings, ASP.NET attributes and `MapGet`, Go router calls, Rails and Laravel routes, Next.js and SvelteKit route files. A repeat in one file counts once and is listed as a duplicate. Mount prefixes are not expanded |
| `public_api_operation_count` | 1 | path × method pairs in OpenAPI/Swagger files |
| `ui_screen_or_page_count` | 1 | file-routed pages, plus the larger of: files in `pages/` (else `screens/`, `views/`), or router path entries. Wildcard routes excluded |
| `cli_command_count` | 1 | subcommand registrations, `bin` and console-script entries, code files directly in a top-level `bin/` or `scripts/` folder |
| `scheduled_job_count` | 2 | scheduler registrations in code, `cron:` in CI workflows, Kubernetes CronJobs, jobs declared in a deployment bundle |
| `event_consumer_count` | 2 | queue, stream and topic consumers: listener annotations, task decorators, consume/subscribe calls with a named topic |
| `domain_entity_count` | 1 | distinct exported interfaces, classes and object types in type/model/entity/schema/dto modules, ORM and `@Entity` classes, Python model classes, Go structs in model folders, Prisma models. Enums and `*Props` types excluded |
| `db_table_or_collection_count` | 1 | distinct table or collection names from `CREATE TABLE`, ORM table declarations, migrations and Prisma models |
| `external_integration_count` | 3 | distinct third-party services recognised among runtime dependencies. Services called over raw HTTP are not seen |
| `datastore_count` | 4 | distinct datastore kinds among runtime dependencies. Several schemas in one database are one datastore |
| `deployment_component_count` | 3 | the largest of: Dockerfiles, compose services with a build, Kubernetes workloads, serverless functions, bundle apps, Procfile processes. With none of those, one process if the code has a server entry point, otherwise zero |
| `config_key_count` | 0.25 | distinct keys in env templates, environment variables read in code, dotted leaf keys of deploy and runtime manifests (at most 200 per file) |
| `permission_or_role_count` | 1 | distinct role or permission names in role enums, unions, lists and checks, plus deployment permission levels |
| `platform_target_count` | 2 | distinct environment names: bundle targets, CI `environment:`, environment-named files and folders; `prod`/`production`, `stg`/`staging`, `dev`/`development` merged |
| `scope_units` | — | Σ weight × count. Log-scaled input of the scope score |

## Maintainability (5)

| Key | Rule |
|---|---|
| `duplication_pct` | share of normalized production lines inside a 10-line window that occurs more than once; feeds the risk score |
| `test_to_prod_sloc_ratio` | test SLOC over production SLOC |
| `test_gap_ratio` | `1 − min(ratio, 0.5) / 0.5`: 1 with no tests, 0 once tests reach half the production size; feeds the risk score |
| `issue_marker_count` | `TODO`, `FIXME`, `HACK`, `XXX` in production files |
| `issue_marker_density_per_ksloc` | markers per 1,000 production SLOC; feeds the risk score |

## Data (2)

| Key | Rule |
|---|---|
| `migration_count` | files under `migrations/`, `migrate/` or `versions/` |
| `schema_namespace_count` | distinct schema prefixes in qualified table names, plus `CREATE SCHEMA` |

## Platform (6)

| Key | Rule |
|---|---|
| `runtime_dependency_count` | runtime dependencies declared in package manifests |
| `network_egress_endpoint_count` | distinct external host domains in production code; the candidates are listed under `environment.egress_hosts` |
| `secret_reference_count` | config key names that look like credentials. Names only, never values |
| `ci_system_count` | CI systems with configuration in the repo |
| `deploy_pipeline_lines` | non-blank lines across CI configuration files |
| `env_specific_code_paths` | branches in code keyed on an environment name |

## Delivery (7)

From `git log` over the measured folder, optionally from `--since`. Week W1 is the
calendar week of the first commit in range.

| Key | Rule |
|---|---|
| `commit_count`, `merge_commit_count` | commits, and those with more than one parent |
| `committer_identity_count` | distinct author addresses, counted and discarded |
| `fix_commit_share` | share of non-merge commits whose subject starts with `fix` |
| `history_span_weeks`, `active_weeks` | weeks from first to last commit, and weeks with any commit |
| `production_churn_lines` | lines added plus deleted in production paths; per-week series under `delivery` |

## Gates (5)

| Key | Rule |
|---|---|
| `automated_test_gate` | a CI file runs a test command |
| `lint_gate`, `typecheck_gate` | a CI file runs a linter, or a type checker |
| `coverage_config_present` | a coverage configuration file or flag exists |
| `e2e_test_file_count` | test files on an end-to-end or smoke path |

## Bookkeeping (4)

| Key | Rule |
|---|---|
| `generated_file_count`, `skipped_large_file_count` | files left out as generated, or as over 1 MB |
| `control_flow_coverage` | share of production SLOC in languages whose functions were analysed |
| `import_graph_coverage` | share of production SLOC in languages with an import graph |

## Pitfalls

- **Examples and docs inflate scope.** A framework repo with a folder of sample apps
  shows hundreds of routes. Exclude it (`--exclude 'examples/*'`) rather than
  restating the count.
- **The same API is counted twice** when an OpenAPI file mirrors the code: once as
  routes, once as spec operations. That is the weighting as defined; keep it the
  same across every project you compare.
- **Config keys can dominate.** At a quarter point each, 150 keys are 37 scope
  units. Check whether they are build work or operations work for this project.
- **Borderline counts move by a few.** Integrations, roles and tables shift
  depending on the rule. Store the rule with the number (`--note`).
- **Git undercounts.** A shallow clone, squashed merges or work left uncommitted
  make the delivery group look quiet. Churn rankings need the production filter.
