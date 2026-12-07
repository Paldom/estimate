<p align="center">
  <img src="assets/icon.svg" alt="Estimate icon: a cairn of stacked stones" width="112"/>
</p>

# Estimate

**Two agent skills that answer "how many mandays will this take?" with a range computed from the measured code and your own delivered projects.**

[Quick start](#quick-start) · [What you can ask](#what-you-can-ask) · [Why](#why-not-just-ask-the-agent) · [How it works](#how-it-works) · [Limits](#limits)

[![CI](https://github.com/Paldom/estimate/actions/workflows/ci.yml/badge.svg)](https://github.com/Paldom/estimate/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![skills.sh](https://skills.sh/b/Paldom/estimate)](https://skills.sh/Paldom/estimate)

> 📂 **Your code and your delivered projects** → 📐 **estimate-project** → 🎯 **a manday range with its evidence**

Estimate is for tech leads, delivery managers and consultants who have to put a number on a software project. `estimate-project` measures the codebase, ranks the logged projects it resembles and computes a low, likely and high manday range. `log-project` turns each delivered project into an anonymized record for the next estimate.

## What you get

- 🔁 **Same question, same range.** Five measured runs, one computed range ([measured](#why-not-just-ask-the-agent)).
- 🧾 **Numbers you can trace.** 82 metrics; every scope count lists the file and line it came from.
- 📚 **Estimates from your own history.** Log delivered projects and the range comes from what they cost.
- ⚖️ **A straight answer on a plan.** "5 weeks with 2 engineers" comes back as a share of the likely value.
- ❓ **Unknowns stay visible.** An unanswered risk is an open question and moves no number.
- 🔒 **Your code is only read.** The analyzer never runs it.

## Quick start

You need Node.js for the installer, Python 3.9 or newer for the bundled scripts, and an agent the [skills CLI](https://skills.sh) supports, such as Claude Code, Codex or Cursor.

```bash
npx skills add Paldom/estimate
```

Open your agent in the repository you want estimated and ask:

```text
How complex is this repo?
```

A measured run, asked how complex a small sample service is, opened its answer like this. Cuts are marked `[...]` and emphasis marks are removed.

```text
ACI 24.6 (Simple), with 61.25 scope units and confidence 80 (Medium). The scope counts
haven't been confirmed by a person yet, so treat both figures as provisional until you
check the list below. [...]

Complexity: one function is complex. `pick_courier` (`app/services/routing.py:4`) scores
13 on cyclomatic complexity; everything else is 3 or below.
Import cycle: `app/services/notify.py` and `app/services/routing.py` import each other. [...]
```

Confirm the counts, then ask what you came for: a number, or a verdict on a plan. `/estimate-project` runs the whole pass.

![Agent session: asked if 5 weeks with 2 engineers is realistic, the skill computes a range and answers 47% of the likely value](docs/demo/demo.gif)

<sub>Illustrative session, compiled from <a href="docs/demo/demo.json">docs/demo/demo.json</a>. Nothing was executed; every line comes from one recorded run of the skill, shortened.</sub>

Until you log a delivered project with its timesheet total, the range is on the `anchor` tier: an illustration built on one bundled reference project. The agent writes its work to `estimation/` in that repository.

| Other ways to install | Command |
| --- | --- |
| Specific agents | `npx skills add Paldom/estimate -a codex -a pi` |
| GitHub CLI 2.90 or newer | `gh skill install Paldom/estimate` |
| Claude Code plugin | `/plugin marketplace add Paldom/estimate`, then `/plugin install estimate@estimate` |

## What you can ask

Two skills cover the job. Ask in your own words, or invoke one by name.

| Ask | You get | Written to | Skill |
| --- | --- | --- | --- |
| How complex is this repo? | 82 metrics, the scope units, and the App Complexity Index with its band and confidence | `estimation/metrics.json` | [estimate-project](skills/estimate-project/) |
| Which of our past projects is this one most like? | The logged records ranked by similarity, which of them are close enough to compare with (sometimes none), and what went wrong on the nearest ones | `estimation/comparison.json` | [estimate-project](skills/estimate-project/) |
| How many mandays will this take? | Low, likely and high with the tier and the open questions. With three or more logged projects, a backtest too | `estimation/estimate.json` | [estimate-project](skills/estimate-project/) |
| Our plan says 5 weeks with 2 engineers. Is that realistic? | A verdict and the plan's share of the likely value, computed after the range so the plan cannot pull the estimate towards itself | | [estimate-project](skills/estimate-project/) |
| What does a second CI system add? | The range with and without that one factor | | [estimate-project](skills/estimate-project/) |
| Log this finished project. | One anonymized record: the measured metrics, the effort with how it was obtained, and what went wrong | `estimation/records/` | [log-project](skills/log-project/) |
| Is this record safe to commit? | Every schema error, name, date and link with its JSON path. The file is not changed | | [log-project](skills/log-project/) |

`/estimate-project` on its own measures, compares and estimates in one pass. `/log-project` starts a record. The terms are explained under [How it works](#how-it-works).

## Why not just ask the agent?

Both ways were run on a real agent: the same five tasks, five runs each.

| 24 / 25 | 0 / 25 | 8 / 8 | 0 / 8 |
|:---:|:---:|:---:|:---:|
| runs passed with `estimate-project` | runs passed without it | correct loads on unseen prompts | false loads on unseen prompts |

| | With `estimate-project` | The same agent without it |
| --- | --- | --- |
| Mandays for one project, asked five times | **One computed range:** 35.2 to 244.3, likely 106.0 | Five hand estimates, likely 88 to 95 |
| Mandays for a second, smaller project, asked five times | **One computed range:** 4.4 to 64.7, likely 27.5 | Five hand estimates, likely 28 to 47 |
| Where the number comes from | Bundled scripts: counted scope times what your logged projects cost per scope unit | The agent reads the records and reasons its way to a number |
| Width of the range | Wide: padded by the worst miss of a backtest on your records, and by at least 40% | Narrower |
| Recording a finished project with `log-project` | 20 of 20 runs | 20 of 20 runs |

<sub>Measured with `scripts/live_evals.py` on Claude Code with `claude-opus-5-5`, 2026-12-04 · pass counts: each skill's `evals/evidence.jsonl` · quoted answers: run transcripts, not committed · a `license` line was added to each skill's frontmatter after measuring; nothing else in the skills changed</sub>

- **Accuracy is not measured.** A run passes when the answer and the written files match what the method computes. Whether the wide computed range or the narrow hand estimate is closer to the real cost shows only on your own delivered projects.
- **`log-project` shows no measured effect.** The agent writes an equally valid record by hand. The skill is the short path to it: one command, a scaffold and a validator.
- **"Without it" keeps the other skill installed.** A baseline with no skill at all was not run.
- **The one failed run** computed the same range and rounded it to whole mandays in its answer.
- **The loading figures** come from held-out prompts kept outside the repo. `estimate-project` was scored on them twice, because its body changed after the first run.

## How it works

```mermaid
flowchart LR
    accTitle: Each project you log becomes evidence for the next estimate
    accDescr: Your repository and your logged projects go into estimate-project, which returns a manday range and a plan verdict, while log-project adds each delivered project to the logged projects.
    repo([Your repository]) -->|1 measure| est[estimate-project]:::focus
    records[(Logged projects)] -->|2 compare, 3 estimate| est
    est -->|3 estimate| range([Manday range])
    est -->|4 check| plan([Plan verdict])
    log[log-project] -->|5 log| records
    classDef focus fill:#FFE27A,stroke:#232F3E,color:#232F3E
```

Bundled scripts do the counting and the arithmetic. The agent gathers the evidence, asks you what no analyzer can see, and reports what the scripts computed.

1. **[Required]** Measure the code, then confirm the scope counts it found.
2. **[Optional]** Compare it with the logged projects.
3. **[Required]** Estimate the range.
4. **[Optional]** Check a stated plan against the range.
5. **[Afterward]** Log the delivered project with `/log-project`. Records with timesheet totals put later estimates on the `logged` tier, so each project you log becomes evidence for the next estimate.

`/estimate-project` runs steps 1 to 3 in one pass. [docs/setup-prompt.md](docs/setup-prompt.md) has a paste-ready prompt for the whole sequence, with a gate after each step.

| Term | What it means |
| --- | --- |
| Scope units | A weighted count of what the system does: 14 counts such as routes, screens, tables, integrations, jobs and deployed components |
| App Complexity Index (ACI) | A 0 to 100 descriptor built from size, control flow, architecture, scope and maintainability risk, in bands from Trivial to Highly Complex. It describes the code and is never multiplied into effort. Its confidence score rates how much was measured and reviewed, not accuracy |
| Range | Low, likely and high in mandays: what your logged projects cost per scope unit, moved only for differences someone can point at, then padded |
| Backtest | With three or more logged projects, each one is predicted from the others. The worst miss sets the padding of the range, never less than 40% |
| Tier | `logged` when the range comes from your delivered projects with timesheet actuals. `anchor` when it rests on records with reconstructed effort or on the bundled reference project |
| Factor | One of nine effort drivers, each present, absent or unknown. An unknown one is listed as an open question and moves no number |
| Unreviewed | The stamp on scope counts that no person has confirmed |

Depth: [method and its sources](skills/estimate-project/references/method.md) · [scoring](skills/estimate-project/references/scoring.md) · [all 82 metrics](skills/estimate-project/references/metrics-catalog.md) · [effort factors](skills/estimate-project/references/effort-drivers.md)

## Limits

- **Without logged projects the range is an illustration.** The `anchor` tier rests on one reference project whose effort was reconstructed from elapsed weeks and team size.
- **Ranges are wide on purpose.** On the three sample projects behind the demo, the backtest missed by up to 57%, so the range is padded by that much.
- **Build effort only, linear in scope.** Client time, procurement and waiting on other teams are not in the mandays. No economy of scale is modelled, so a small project is an extrapolation.
- **Complexity outside Python is approximated.** Python is parsed. Other languages go through a regex scanner that was validated against a parser for JavaScript and TypeScript only.
- **The anonymization scan is a tripwire.** It finds the names in your terms file, dates and links. It cannot know a name you did not list.
- **Out of scope:** story points, sprint planning, a price, a forecast, and the complexity of a single function.

## Contributing

Issues and pull requests are welcome. Start with [CONTRIBUTING.md](CONTRIBUTING.md) and the [Code of Conduct](CODE_OF_CONDUCT.md). Questions and bugs go through [SUPPORT.md](SUPPORT.md) and the [issue templates](https://github.com/Paldom/estimate/issues/new/choose), security concerns through [SECURITY.md](SECURITY.md), never a public issue.

### Repository structure

| Path | What is there |
| --- | --- |
| `skills/` | The two skills: `SKILL.md`, scripts, references, evals and the measured evidence |
| `docs/` | [Authoring guide](docs/skill-authoring.md), [eval method](docs/evals.md), [README standard](docs/readme-standard.md) |
| `scripts/` | The gate behind `make check`: validator, eval scorers, self-checks |
| `.claude/`, `.claude-plugin/` | Hooks, the bundled `add-skill` and `publish-repo` skills, plugin manifests |

Agent instructions live in [AGENTS.md](AGENTS.md). `make check` runs the full gate, CI enforces it on every pull request, and `make hooks` installs the commit-time layer. The page is text first: the demo is its only image, compiled from the storyboard [docs/demo/demo.json](docs/demo/demo.json).

## License

[MIT](LICENSE) © 2026 Paldom. Changes are listed in [CHANGELOG.md](CHANGELOG.md).

<!-- attribution:start -->
---

[![Built with skillskit](https://img.shields.io/badge/built%20with-skillskit-F5A623)](https://github.com/Paldom/skillskit)

Scaffolded with [skillskit](https://github.com/Paldom/skillskit) — eval-first Agent
Skills tooling. This line is yours to delete; nothing checks for it.
<!-- attribution:end -->
