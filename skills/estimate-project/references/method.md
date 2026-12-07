# Estimation method

What `scripts/estimate.py` computes, why it is built this way, and where it stops
being trustworthy.

**Contents:** [Principle](#principle) · [Arithmetic](#arithmetic) · [Tiers](#tiers) ·
[Range and backtest](#range-and-backtest) · [Agreed class](#agreed-class) ·
[Phases and reserve](#phases-and-reserve) · [Plan check](#plan-check) ·
[Limits](#limits) · [Evidence](#evidence)

## Principle

Count, then compute, and use judgment last and only with evidence.

- **Count**: scope units, from a measured profile or from scope counts that are all
  stated. An unstated count is not zero, so the script refuses a counts file that
  leaves one out.
- **Compute**: what logged projects cost per scope unit, applied to this project.
- **Judge**: nine named factors, each moved only when its state is verified.

The starting point is the outside view: what comparable projects actually cost,
accidents included. The estimate leaves that starting point only for a difference
somebody can point at, and it prints the outside view beside the result so the
effect of every adjustment is visible.

## Arithmetic

For each record `i` in the class, with effort `E_i`, scope units `U_i` and recorded
factors `F_i`, and for the new project with `U` units:

```
projection_i = (E_i / U_i) × U × ratio_i + additive_i
```

- `E_i / U_i` is the record's **all-in rate**. It already contains whatever went
  wrong on that project.
- `ratio_i` is the product, over multiplier factors whose state in the new project
  is **known**, of `m_new / m_i`.
- `additive_i` does the same for additive factors: the new project's amount replaces
  the record's own share, scaled by `U / U_i`.
- A factor whose state is **unknown** in the new project changes nothing.
- Where a **record is silent** on a factor, a verified risk counts in full and a
  verified absence earns no credit. That errs high on purpose, and it can count a
  cost twice if the record had the factor without saying so. The script warns and
  names those factors.

The **likely** value is the median of the projections. The **outside view** is the
median with no factor moved.

Two consequences, both checked by `--self-test`:

1. An unanswered checklist returns the class as it was. For the built-in reference
   project (314.75 units, 130 mandays) the answer for a 314.75-unit project is 130.0.
2. A project verified to have exactly the reference's factors also returns 130.0.
   Factors are differences from the class, never a surcharge on top of it. Applying
   the multipliers to an all-in rate again would count them twice.

Factor values are in `references/effort-drivers.md`. A multiplier counted per
occurrence is raised to the count and capped where a cap is given.

## Tiers

| Tier | Class | What to call the result |
|---|---|---|
| `logged` | delivered projects with timesheet actuals | "from N logged projects", with the backtest |
| `anchor` | none of those; records with reconstructed or estimated effort, else the built-in reference project | illustrative |

A record enters the `logged` class only if its effort method is `timesheet`, its
status is `delivered`, it is not a sub-phase, it was made under this contract
version, and it has scope units and a total. Reconstructed effort (elapsed weeks
times team size) is somebody's guess fed back in, and an in-flight project's
timesheet covers only part of the scope.

There is no "calibrated" tier. A count of records says how much history there is,
not how well it predicts. What speaks to that is the backtest.

## Range and backtest

```
low  = min(projections_low)  × (1 − pad)
high = max(projections_high) × (1 + pad)
```

- The spread comes from the class: every class record's projection is inside the
  range.
- **Backtest.** With three or more logged projects, each one is predicted from the
  others, using the factor states it recorded. The miss, `actual / predicted − 1`,
  is printed per project. This is the only evidence here of how well this history
  predicts.
- `pad` is 0.40, or the worst backtest miss when that is larger. It never narrows
  below 0.40: an estimate made before the user interface design is complete is
  rarely better than that, and three or four projects cannot show otherwise.
- When `U` is outside half the smallest to twice the largest class size, the result
  is flagged as extrapolated and `pad` grows by 0.20. Nothing logged supports
  linear scaling that far.
- Verified additive items carry their own low and high, so verifying one widens
  the range slightly while moving the likely value.

It is a **planning range**. It is not a confidence interval: nothing here measures
how often the true cost falls inside.

## Agreed class

By default the class is every eligible record. `--use id,id` narrows it to a
reference class the user has agreed to, and `--use-reason` records who agreed and
why. The headline range then comes from that class, and the range over every
record is printed beside it, so a convenient subset cannot hide what the rest of
the history says. Never narrow the class on your own judgment.

## Phases and reserve

- `--phases` applies the shares of the one reference project (discovery 12,
  prototype 14, data platform 28, feedback 6, build 34, CI/CD 8, UAT 12, rework 10,
  handover 6, out of 130) to the likely value. It is that project's mix, useful to
  see where effort tends to go. It is not a plan for another kind of project, it
  is not produced under 30 mandays, and it is off unless asked for.
- The rework reserve is 15 to 25% of the likely value when the absence of an
  automated test gate is verified. It is one effect seen twice, not two: the factor
  raises the total, and the reserve says how much of that total to hold back for
  after UAT. It is **inside** the total. On the reference project post-UAT rework
  was about 17% of effort, or 26% with the UAT fix wave included.

## Plan check

`check` compares a stated plan (mandays, or weeks × FTE × 5) with an estimate that
is already on disk. The stated number never enters `range`. That separation is the
point: people shown a number first estimate towards it, and so do language models.

Verdicts: below the range; inside the range, below the likely value; inside the
range, at or above the likely value; above the range. "Inside the range" alone is
weak comfort when the range is wide, so the share of the likely value is printed
too. The check compares effort with capacity. It knows nothing about the calendar:
a plan can have enough mandays and still miss its date waiting on another team.

## Limits

- **One reference, reconstructed.** Without logged timesheet projects every number
  rests on a single project whose effort was rebuilt from elapsed weeks and an
  assumed team size. Treat the anchor tier as a worked example of the method.
- **Linear in scope units.** No economy or diseconomy of scale is modelled, and
  there is no fixed term: a tiny project is estimated near zero although setup,
  access and deployment have a floor. Use the line-item cross-check for small work.
- **Factor values are priors.** They were proposed from one project's history, not
  fitted. They also move together in practice, and multiplying them assumes they
  do not. The script warns when verified factors exceed anything the class carried.
- **The backtest is in-sample.** It replays the history against itself. It can show
  that the history predicts badly. It cannot prove it will predict the next
  project well.
- **Build side only.** Client time, procurement and waiting on other teams are not
  in the mandays. Waiting shows up as calendar time, not effort.
- **Team and tools are not inputs.** The class's rate carries its team's seniority
  and tooling. A different team is a different class.
- **Assisted coding is not a divisor.** See below.

## Evidence

- **Count, compute, judge.** S. McConnell, *Software Estimation: Demystifying the
  Black Art* (2006), chapter 7; contents at
  <https://www.pearson.de/media/muster/toc/toc_9780735635135.pdf>.
- **Estimate ranges narrow slowly.** S. McConnell, "Software Development's Cone of
  Uncertainty", Construx, 2010,
  <https://www.construx.com/wp-content/uploads/2019/02/CxWhitePaper_ConeOfUncertainty.pdf>:
  0.25× to 4× at initial concept, about 0.8× to 1.25× at user-interface-design
  complete, and that is the best case for skilled estimators on a controlled project.
- **Outside view.** B. Flyvbjerg, "From Nobel Prize to Project Management", Project
  Management Journal 37(3), 2006, doi:10.1177/875697280603700302; D. Kahneman and
  A. Tversky, "Intuitive Prediction", TIMS Studies in Management Science 12, 1979.
- **Overruns are the norm.** K. Moløkken and M. Jørgensen, review of effort
  estimation surveys, ISESE 2003, doi:10.1109/ISESE.2003.1237981: most projects
  (60 to 80%) overrun effort or schedule, and the average overrun reported across
  the surveys is 30 to 40%. Surveys to 2003, mostly self-reported.
- **Anchoring.** J. Aranda and S. Easterbrook, "Anchoring and Adjustment in Software
  Estimation", ESEC/FSE 2005,
  <https://www.cs.toronto.edu/~sme/papers/2005/ESEC-FSE-05-Aranda.pdf>: the same
  specification drew mean estimates of 6.8 months after a remark of "2 months" and
  17.4 after "20 months" (n = 23). For language models: G. Çalikli and M. Alhamed,
  Proc. ACM Softw. Eng. 2(FSE), 2025, doi:10.1145/3715771 — estimates shift with the
  way the request is framed, in a pattern like anchoring.
- **Models should not estimate unaided.** F. Alaswad, E. Poovammal and
  M. Aljaddouh, "From COCOMO to GPT", IEEE Access 14, 2026,
  doi:10.1109/ACCESS.2026.3671204: zero-shot language models consistently
  underperform task-specific models on effort datasets and suit qualitative
  decision support. Hence a script and logged data here, not a model's guess.
- **Multiplicative factors need local data.** *COCOMO II Model Definition Manual*,
  version 2.1, USC, 2000: effort = A × Size^E × Π multipliers, with the advice to
  fit the constants to local projects. Mirror:
  <https://www.rose-hulman.edu/class/cs/csse372/201310/Homework/CII_modelman2000.pdf>.
- **Assisted coding raises output more than delivery.** M. Demirer, L. Musolff and
  Y. Yang, NBER Working Paper 35275, 2026, <https://www.nber.org/papers/w35275>:
  cumulative commits up about 240% across tool generations, releases up about 30%.
  F. Chen and J. Stratton, working paper, 2026, <https://fion.ac/jellyfish.pdf>:
  lines of code up 44.0% with agents, resolved issues up 13.7% and not
  statistically significant, review time up 58.5%. Becker et al., arXiv:2507.09089:
  16 experienced developers took 19% longer with AI tools on their own
  repositories. Working papers and one small trial; the direction is consistent.
  Do not divide an estimate by a claimed coding speedup. Log projects delivered
  with the tools in use and let the class's rate carry the effect.
