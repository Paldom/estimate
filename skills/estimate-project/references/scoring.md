# Scoring: the App Complexity Index and its confidence

How `scripts/measure.py` turns metrics into scores, what the scores can and cannot
carry, how the scanner was checked, and where the definitions come from.

**Contents:** [Formula](#formula) · [Withheld scores](#withheld-scores) ·
[Confidence](#confidence) · [How the index behaves](#how-the-index-behaves) ·
[Scanner validation](#scanner-validation) · [Other tools](#other-tools) ·
[Sources](#sources)

## Formula

`norm_linear(x, lo, hi) = clamp(100 · (x − lo) / (hi − lo), 0, 100)`
`norm_log(x, lo, hi) = clamp(100 · (ln max(x, lo) − ln lo) / (ln hi − ln lo), 0, 100)`

| Category (weight) | Terms: weight · norm(metric, lo → hi) |
|---|---|
| `code_size` (0.20) | 0.70 · log(`production_sloc`, 1,000 → 1,000,000) + 0.20 · log(`source_file_count`, 50 → 10,000) + 0.10 · linear(`language_count`, 1 → 8) |
| `control_flow` (0.25) | 0.45 · linear(`p95_cyclomatic`, 3 → 25) + 0.25 · linear(`avg_cyclomatic`, 1.5 → 8) + 0.20 · linear(`function_pct_cc_gt_10`, 0 → 0.25) + 0.10 · linear(`max_cyclomatic`, 10 → 80) |
| `architecture` (0.20) | 0.35 · linear(`cycles_per_module`, 0 → 1) + 0.25 · linear(`largest_scc_pct`, 0.02 → 0.30) + 0.25 · linear(`p95_module_fanout`, 2 → 25) + 0.15 · linear(`import_edges_per_module`, 2 → 20) |
| `scope` (0.25) | log(`scope_units`, 5 → 1,000) |
| `maintainability_risk` (0.10) | 0.35 · linear(`duplication_pct`, 0.03 → 0.20) + 0.25 · linear(`large_file_pct`, 0.02 → 0.20) + 0.25 · linear(`test_gap_ratio`, 0 → 1) + 0.15 · linear(`issue_marker_density_per_ksloc`, 0 → 10) |

`ACI = round(Σ weight · category, 1)`. Bands: under 20 Trivial, under 40 Simple,
under 60 Moderate, under 80 Complex, otherwise Highly Complex. The anchors are where
a term saturates, not a line between good and bad. Weights and anchors are read from
`assets/contract.json`; the table mirrors that file.

Worked example, one measured reference project: 30,286 production SLOC in 160
files, p95 CC 12, no import cycles, 314.75 scope units, no tests. Category scores
43.2, 43.1, 7.7, 78.2 and 36.2 give ACI 44.1, Moderate. Scope alone contributes
19.5 of those points.

## Withheld scores

A category score is withheld when one of its inputs is missing, or when
`control_flow_coverage` or `import_graph_coverage` is under 0.8 — a graph of the
TypeScript half of a Go-and-TypeScript system would read as a tidy architecture.
The ACI is withheld unless all five categories are present. A leftover renormalized
over four categories is not the same quantity as a full score.

A gap may be filled only with values that another tool produced in this session, or
that the user supplied. State every input of the category, each with the rule that
says where it came from:

```bash
python3 "${CLAUDE_SKILL_DIR}/scripts/measure.py" <repo> \
  --set cycles_per_module=<cycles / modules> --set largest_scc_pct=<share> \
  --set p95_module_fanout=<n> --set import_edges_per_module=<edges / modules> \
  --note p95_module_fanout="<tool and what it treats as a module>"
```

Never fill a gap with a typical value, a zero, or the numbers of another project.
A stated input is recorded with its rule, and the definitions must match the ones in
`references/metrics-catalog.md` (a module is a file; a cycle is a strongly connected
component of more than one module).

## Confidence

Starts at 100. Labels: 85 and up High, 65 to 84 Medium, lower is Low.

| Deduction | When |
|---|---|
| −10 | functions analysed for under 80% of production code |
| −10 | import graph covers under 80% of production code |
| −10 | no git index, so generated and vendored files were separated by name only |
| −10 | the file list was cut at the path limit |
| −10 | no README, docs folder or API spec to check scope against |
| −10 | no person has confirmed the scope counts (`--reviewed` lifts it) |
| −5 | one or more scope counts were stated, not measured |
| −5 | CC outside Python comes from the regex scanner, not a parser |
| −5 | files or detectors that could not be analysed |

The score rates coverage and review, not accuracy. A run can score High and still
miss an integration called over plain HTTP, and the score does not say which way a
missing piece biases the result. Cognitive complexity and a maintainability index
are not measured at all.

## How the index behaves

- **It describes; it does not price.** Use `scope_units` as the size driver for
  effort and the ACI to compare systems and flag risk. Multiplying effort by the ACI
  counts scope twice, since scope is a quarter of it.
- **Scope saturates at 1,000 units.** Larger systems all score 100 there; compare
  them on raw units.
- **No tests is a quarter of the risk score** on its own. It is one flag, not a
  maintainability verdict.
- **`language_count` is visible.** Four languages against one moves the ACI by
  roughly 0.9 points.
- **Small repositories score near zero on size** (under 1,000 SLOC and 50 files),
  so their ACI is mostly scope and control flow.
- **Cycles are counted per module.** One cycle in a four-module tool weighs more
  than ten cycles in a two-hundred-module service. Read `largest_scc_pct` with it.
- **An API spec raises scope.** Routes in code and operations in a spec both count,
  so the same service scores higher with an OpenAPI file than without. Compare
  projects that follow the same convention, or note the difference.
- **The bands are labels.** Anchors, weights and band edges were set on one
  reference project. "Complex" means "high on this scale", not "must be refactored".

## Scanner validation

Checked on 2026-12-04 against tools that use a real parser, on pinned public
repositories. "Identical" means the same CC for the same function.

| Sample | Reference | Functions matched | CC identical | Within ±1 |
|---|---|---|---|---|
| express 4.21.2, JavaScript | ESLint 9.17.0 `complexity`, typescript-eslint parser 8.18.1 | 320 of 320 | 99.7% | 100% |
| excalidraw v0.18.0, TypeScript and TSX | same | 3,468 of 3,474 | 81.1% | 92.7% |
| fastapi 0.115.0, Python (`ast` path) | lizard 1.17.31 | 1,151 | 98.0% | 99.8% |

On the TypeScript sample this analyzer was lower for 16.4% of functions and higher
for 2.5%. Most of that is definition: ESLint counts optional chaining and default
parameter values, and this method does not. Counting optional chaining the ESLint
way lifts "identical" to 90.8%. ESLint also reported about 1,300 expression-bodied
arrows that this method does not treat as functions, which is why the average over
this analyzer's functions (3.55) sits above ESLint's average over all of them
(3.17). So scanner CC is an approximation: per-function values lean low, averages
lean high, and both compare only with numbers from this analyzer.

Not validated: Go, Rust, Swift, Kotlin, PHP, Scala, Java, C#, C and C++ run through
the same scanner but were not compared with a parser.

## Other tools

Counts from `scc`, `cloc`, `tokei`, lizard, ESLint, madge or dependency-cruiser will
not equal these, and that is expected:

- Line counters differ on what a comment or a generated file is. `scc` also prints a
  per-file complexity figure that its own README calls an approximation comparable
  only within one language, and a COCOMO cost line. Neither is an effort estimate.
- Cycle counts depend on whether type-only imports are followed. dependency-cruiser
  leaves them out unless `tsPreCompilationDeps` is on; madge leaves them out with
  `skipTypeImports`. This analyzer leaves them out.
- Cognitive Complexity (SonarSource) is a different measure: it adds for nesting and
  counts a whole `switch` once, where cyclomatic complexity counts every `case`.

## Sources

- T. J. McCabe, "A Complexity Measure", IEEE TSE SE-2(4), 1976,
  doi:10.1109/TSE.1976.233837 — predicates plus one; 10 as "a reasonable, but not
  magical, upper limit".
- A. H. Watson, T. J. McCabe, NIST Special Publication 500-235, 1996,
  <https://www.mccabe.com/pdf/mccabe-nist235r.pdf> — a short-circuit boolean
  operator adds a decision.
- G. A. Campbell, "Cognitive Complexity", SonarSource, v1.7, 2023,
  <https://www.sonarsource.com/docs/CognitiveComplexity.pdf>
- ESLint `complexity` rule, <https://eslint.org/docs/latest/rules/complexity> —
  counts optional chaining and default values.
- `scc`, <https://github.com/boyter/scc> — complexity as an approximation; COCOMO
  output on by default.
- dependency-cruiser options,
  <https://github.com/sverweij/dependency-cruiser/blob/main/doc/options-reference.md>;
  madge, <https://github.com/pahen/madge>
- The anchors, weights, scope weighting and confidence scheme are this repository's
  own method, calibrated on one reference project. They are not an industry standard.
