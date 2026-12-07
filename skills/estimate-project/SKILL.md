---
name: estimate-project
description: Measures codebase metrics (cyclomatic hotspots, import cycles, route and table counts, ACI complexity index), ranks logged projects by similarity, and plans effort as a manday range. Use when asked how complex or tangled a repo is, how many mandays or weeks it takes, if a plan is realistic, or which past work it resembles. Not for logging records, story points, refactoring, one function or costs.
license: MIT
argument-hint: "[repo path, or what to estimate]"
---

# estimate-project

Three questions about a software project, answered by scripts instead of intuition:
how complex is it, which logged projects resemble it, how many mandays will it take.

## When NOT to use

- Writing or validating a project record: that is the `log-project` skill.
- Story points, sprint planning, task breakdown, a price, a cloud bill, a forecast.
- One function's or one file's numbers, refactoring, Big-O, or what a metric means.
- Comparing things that are not project records: branches, libraries, documents.

## Which steps

| Asked for | Steps |
|---|---|
| Complexity, size, hotspots, scope counts, the index | 1 |
| Similar past projects, a reference class, what went wrong before | 1, 2 |
| Mandays, weeks, a range, a rework reserve, what a risk or change adds | 1, 3 |
| Whether a stated plan, budget or deadline is realistic | 1, 3, 4 |
| Nothing specific: "estimate this project", a bare `/estimate-project` | 1, 2, 3 |

- Run only those steps: a complexity question gets no mandays, a similarity question
  no effort figure. A deadline, budget or guess in the request is input to step 4
  only and never decides a count, a factor or a class.
- Paths below are relative to the measured repo. If that is not the working
  directory, pass `<repo>/estimation/...` to `--profile`, `--records`, `--out` and
  `--estimate`. Records kept elsewhere: `--records <dir>` in steps 2 and 3.
- If a script exits with an error, report it and correct the command; never count,
  rank or estimate by hand instead. Without `CLAUDE_SKILL_DIR`, `scripts/` and
  `assets/` are in this skill's folder.

## Workflow

1. **Get the profile.** Use the file the user names, or the one made earlier in
   this session. Otherwise:

   - **Existing code: measure it.** `<repo>` is the folder the user named, else `.`;
     in a monorepo, the component's folder rather than the root. A leftover
     `estimation/metrics.json` may describe another commit: measure again and
     restate its `overrides`.

     ```bash
     python3 "${CLAUDE_SKILL_DIR}/scripts/measure.py" <repo>
     ```

     It reads files as text, never runs the target, and writes
     `<repo>/estimation/metrics.json`. Flags: `--exclude '<glob>'`, `--since <date>`
     (the build start; ask, do not guess), `--no-git` (a checkout you do not trust),
     `--timeout <seconds>`. Do not run the project's install, build or test commands.

     Check each scope count against its `evidence` entries. Samples, docs or
     fixtures counted → rerun with `--exclude`. A detector demonstrably wrong →
     `--set <key>=<n> --note <key>="<rule>"`. Otherwise keep the measured value: do
     not restate a count for taste, zero the spec operations because they mirror
     the routes, or edit the JSON. Then ask the user to confirm the counts and what
     no analyzer sees: integrations over plain HTTP, roles kept as data,
     environments defined elsewhere. After a person confirmed them in this session,
     rerun with the same flags plus `--reviewed`. Until then the scope is
     unreviewed: say so.

   - **Planned work: write `estimation/scope.json`**, a flat JSON of the counts
     named under `scope_weights` in `assets/contract.json`, each from a scope
     document or the user, `0` only where they said there is none. Step 2 works on
     the counts stated; step 3 needs all 14: if some are missing and nobody can
     supply them, list them and stop. Never guess one.

2. **Rank the logged projects**, read from `estimation/records/`:

   ```bash
   python3 "${CLAUDE_SKILL_DIR}/scripts/compare.py" --profile <metrics or scope file>
   ```

   It writes `estimation/comparison.json`. If the user states a difference the
   metrics cannot show (another team, another delivery model), rerun with
   `--drop <id>="<who said what>"`. A missing field is not a difference: never drop
   or promote a record on your own judgment. With no records, say so. Copy
   `assets/reference-records/*.json` there only when the user asks for a baseline,
   and say what they are: three records from one team, none with timesheet actuals.

3. **Settle the factors, then compute the range.** For each of the nine factors in
   `references/effort-drivers.md`: present (with a count), absent, or unknown.
   Present and absent each need evidence: an artifact, a measurement, or who said
   it. Not mentioned means unknown, never absent. The script settles on its own
   what the profile shows: never pass a flag on the profile's numbers. Ask that
   file's checklist when someone can answer; otherwise go on with the open
   questions as part of the answer. Pass a flag only for a factor with evidence:

   ```bash
   python3 "${CLAUDE_SKILL_DIR}/scripts/estimate.py" range --profile estimation/metrics.json \
     [--present <factor>[:<count>]="<evidence>"] [--absent <factor>="<evidence>"]
   ```

   For planned work `--counts estimation/scope.json` replaces `--profile`. The
   result goes to `estimation/estimate.json`.

   - **Unreviewed scope.** The script refuses a profile nobody confirmed. Get the
     counts confirmed (step 1), or pass `--allow-unreviewed` only when the user
     says to go ahead without that. With neither, stop and report the profile and
     what needs confirming.
   - **Class.** Every record that is a delivered whole project with timesheet
     actuals under this contract version. It is not step 2's similarity class:
     "nothing logged is similar" and a `logged` range can both hold, so report
     both. `--use <id,id> --use-reason "<who agreed, why>"` narrows it, only to
     records the user agreed to; a `--drop` from step 2 does not carry over.
   - **Options.** `--fte <n>` also prints weeks; `--phases` a phase split, only when
     asked for one; `--item <label>:<count>:<S|M|L>` a bottom-up cross-check. "What
     does X add?": run twice, only that factor changed, the second with `--out -`.

4. **Check the stated plan**, always after a fresh step 3. Pass `--mandays <n>`, or
   weeks and team size and let the script convert:

   ```bash
   python3 "${CLAUDE_SKILL_DIR}/scripts/estimate.py" check --weeks <n> --fte <n>
   ```

## What to report

Asked for one count, give that count with its rule and evidence. Otherwise relay the
script's report with the figures exact and nothing dropped: warnings, open
questions, "Read before using these numbers", records left out. On top of that:

- **Complexity**: the scope units, and the index with its band or that it is
  withheld (under 80% coverage) and why: never add up a partial total or state the
  missing inputs yourself. The confidence score rates coverage and review, not
  accuracy.
- **Similar projects**: the reference class, or plainly that there is none. For the
  nearest one to three: what went wrong, what was cheap and what was deferred, put
  as questions for this project, not predictions.
- **Effort**: low, likely and high in one sentence with the tier as the script
  words it, never the likely value alone and never "calibrated". An `anchor` range
  is illustrative. The rework reserve is a share inside the total, not on top.
  Close with what would narrow the range: finished projects logged with timesheets.
- **Plan check**: the verdict and the plan's share of the likely value. Inside a
  wide range is not the same as realistic, and calendar blockers are not covered.

## Gotchas

- **The index is a descriptor, not effort.** It already contains scope; never
  multiply effort by it or turn it into time.
- **Factors are differences, not surcharges.** The class's rate already contains
  what went wrong there. Never multiply the script's result by a factor again.
- **Do not divide by a coding-assistant speedup.** Report the range as computed:
  projects logged with those tools carry the effect (`references/method.md`).
- **No reference class is an answer.** Do not promote the least-bad record. A record
  sharing a few size metrics can score 1.00 and be another kind of system; a
  sub-phase never stands in for a project; an in-flight project cannot calibrate;
  two or three records from one team are anecdotes, not what is typical.
- **Early warnings change no number.** No signed scope, a design still changing:
  report them as risks. Do not widen or shift the range by feel.
- **Small projects are extrapolations**, the mandays are build side only, and a
  line-item cross-check outside the range is reported beside it, not merged.

## Bundled files

- `scripts/`: `measure.py`, `compare.py`, `estimate.py`, each with a `--self-test`.
- `references/metrics-catalog.md` (every metric's rule) and `references/scoring.md`
  (index formula, withheld scores, confidence). Read before explaining a score.
- `references/comparison-method.md`: similarity, class rules, planned-work input.
  Read when a ranking is questioned.
- `references/effort-drivers.md`: the nine factors and the checklist. Read before
  step 3. `references/method.md`: arithmetic, tiers, backtest, limits, published
  evidence. Read before defending a number.
- `references/driver-catalog.md`, `references/reference-projects.md`: the driver
  metrics a record can carry; where effort went on two anonymized projects.
- `assets/contract.json` (read-only, shared with `log-project`) and
  `assets/reference-records/` (starter records).
