# Setup prompt: estimate a repository end to end

The two skills compose into one workflow: `estimate-project` measures, compares
and estimates, and `log-project` supplies the records in between. The prompt below
runs four steps in the repository you want estimated, stops at a gate after each
one, and takes no git action.

1. **[Required]** Install the skills — `npx skills add Paldom/estimate`
2. **[Required]** Open your coding agent in the repository to estimate and paste the block
3. **[Optional]** Have timesheet exports of finished projects at hand; step 2 asks for them
4. **[Afterward]** When the project is delivered, log it with `/log-project` so the next estimate has one more record

In Claude Code the block starts a goal. In another agent, paste it without the
`/goal` prefix.

```text
/goal Produce a defensible manday estimate for this repository with the estimate-project and log-project skills, in four gated steps. Work in the repository root. Take no git action: no commit, push, add, stash, reset or checkout. Do not run this project's install, build or test commands. Write only inside estimation/.

Step 1 - measure (skill: estimate-project)
Measure this codebase. Check every scope count against its evidence. Then ask me to confirm what code cannot show: integrations called over plain HTTP, roles, environments, deployed processes.
Gate: estimation/metrics.json exists, and you reported the ACI (or why it is withheld), the scope units, the confidence score with every deduction, and every "read before using these numbers" note. Do not mark the scope as reviewed unless I confirmed the counts in this session.

Step 2 - records (skill: log-project)
List the records in estimation/records/. Ask me whether any finished project is still unlogged. For each one I name: ask where its effort number comes from, total any timesheet with the skill's script, anonymize, validate.
Gate: every record validates with zero errors, and for each one you told me whether it counts for calibration. With no records at all, say so and go on.

Step 3 - compare (skill: estimate-project)
Rank the records by similarity to the profile.
Gate: you reported the ranking, the reference class or that there is none, the records that could not be compared and why, and what blew up on the nearest projects. No effort figure in this step.

Step 4 - estimate (skill: estimate-project)
Settle the nine factors, each with evidence. Ask me the open checklist questions once, then go on with what is known. Compute the range before considering any deadline or budget I mentioned. If I gave a plan, check it against the written estimate afterwards.
Gate: estimation/estimate.json exists, and you reported low, likely and high with the tier, the class table, every factor with its evidence, the open questions, the phase split or why there is none, and every warning.

Finish with one summary: the range and its tier in one sentence, the three largest risks seen on the nearest projects, what would narrow the range, and the files you wrote. If a gate cannot be met, stop at that step and tell me what is missing.
```

## What each gate protects

| Gate | Stops |
|---|---|
| Step 1 | an estimate built on scope counts nobody confirmed, or on an index that was filled in by guesswork |
| Step 2 | reconstructed effort passing as actuals, and client names or dates reaching a record |
| Step 3 | "a similar project" chosen from memory, a sub-phase counted as a project, a neighbour's cost read off as the estimate |
| Step 4 | a single number, a range bent towards a stated deadline, unknown risks treated as absent |

With no logged projects the estimate comes out on the `anchor` tier: figures that
rest on one reference project with reconstructed effort. They show how the method
works. They are not a forecast for your team until your own timesheet records
replace them.
