# Reference projects

Two anonymized delivered projects and one sub-phase, kept as experience to check an
estimate against. They are examples from one team in one kind of stack. Neither
has timesheet actuals, so they never calibrate a rate; they show where effort went
and what plans left out.

**Contents:** [Project A](#project-a-data-app-prototype-to-pilot) ·
[Project 01](#project-01-analytics-dashboard-with-a-serving-schema) ·
[Schema phase](#schema-contract-phase-of-project-01) ·
[Patterns](#patterns-across-both) · [What to log next time](#what-to-log-next-time)

## Project A: data app, prototype to pilot

An enterprise operations-planning app: a single-page front end and an API served
by one process, on a managed lakehouse platform with a managed Postgres serving
layer and an NL-to-SQL assistant. No automated tests.

- **Size**: 30,286 production SLOC in 160 files; 73 routes (all in one module),
  60 spec operations, 14 pages, 42 tables across three schemas, 3 integrations,
  6 deployment targets. 314.75 scope units; ACI 44.1.
- **Effort**: about 130 mandays on the build side, range 89 to 187, **reconstructed**
  from seven build weeks and an assumed team of about 3.4 FTE, then split by
  artifact evidence. About 0.41 mandays per scope unit: one point, not a rate.
- **Plan**: 21 working days planned, about 35 used. Roughly 1.7 times the plan.

Where the effort went, most expensive first:

1. Headline metric definitions kept changing across feedback rounds, and the same
   screens were rebuilt each time. The largest source of rework.
2. Switching from mock to real data with a second data owner. Seven tables moved
   from stand-ins to live sources; three items were still blocked at the end.
3. The data driver returned numerics as strings and shifted dates by time zone.
   It was fixed route by route before one sweep set a rule.
4. A platform tier migration and an auth rewrite in the middle of the build, with
   recurring friction over permissions and grants.
5. A second CI pipeline added to mirror the first; names, targets and branch rules
   drifted apart.
6. No automated tests, so UAT and manual checks carried regression. UAT and what
   followed took about a quarter of the effort.
7. Every route in one module and a mock API kept in lockstep with the real one:
   merge conflicts and drift.
8. Handover planned late, which squeezed the last build weeks.

What cost less than expected: one process for app and API; feature flags to hide
unfinished modules; a mock mode that kept the UI usable while data landed; table
names driven by configuration per environment; a data dictionary generated from code.

## Project 01: analytics dashboard with a serving schema

A field-sales dashboard: 14 routed pages (8 in navigation), 22 serving tables with
22 stable views, 386 columns under field-level lineage, about 69 declared KPIs, an
AI summary board shipped with pre-written text. About 2 people, 23 active days over
55 calendar days. **No effort was recorded.**

Where the time went, by observed share of activity:

1. Validating the specification against the live catalog. 47 findings, 13 critical;
   each critical one changed a contract and forced a schema change, a documentation
   update in two places and often a new sign-off.
2. Keeping two lineage registries in step by hand.
3. A design rebase onto a new drop that reached data scope, geography and tests.
4. Scaling every KPI and chart at each drill level; three pages froze at the wrong
   level and were found by hand.
5. Review and merge cycles on a schema repository owned by another team.
6. Labels and graceful degradation for data that was missing or lagged.
7. Training and walkthrough material: several days, absent from the plan.
8. Blocked access: a ready build waited on a re-login; queries were refused.

Hidden work that was in no feature list: a second check of every proposed table
(three proposal claims were refuted by the live data); re-review after any column
dropped from a signed-off table; keeping display names separate from identity keys;
deciding what to do with retired code; mock layers that turn into rework at
cut-over; parity between two homes of the same schema.

After sign-off about 120 change requests arrived. One was cosmetic. The rest
needed new rules or new feeds. The warning signs were all visible earlier: no
signed scope, an open gap list, a design described as still iterating.

Eighteen items were deferred:

| Kind | Count | Lesson |
|---|---|---|
| not yet live | 4 | each needed a feed or job owned by another team; scope it as "UI ready, feed pending" and do not count it delivered |
| live but narrower than intended | 6 | the commonest kind: full UI over fewer levels, fewer products or illustrative numbers. Each page looks complete, so the gap hides |
| deliberately out of scope | 4 | written down, so they were decisions; two were the usual "while you are in there" requests |
| known issues carried into release | 4 | actively wrong, not merely incomplete; reserve time for them |

## Schema-contract phase of Project 01

A sub-phase measured from version history: 18 serving tables, 314 columns, 25
KPIs grounded, 3 contributors, 22 commits over 12 calendar days. Effort between 12
person-days (distinct author-days with commits, a floor) and 27 (all three
full-time on every commit day). Never count it as a project of its own.

What drove churn: one division with a structurally different hierarchy (four split
tables, later merged back, four sign-offs reopened); three competing sources of
truth for metric definitions (about 7 real discrepancies in 25 KPIs, each needing a
proof query); tables for AI-generated content redesigned three times; sources
awaiting promotion that blocked sign-off; one change of key strategy across every
table.

Ratios from this one phase, as priors to test and not as rules:

| Ratio | Value |
|---|---|
| serving tables per app page | 2.25 |
| columns per mapped UI component | about 12.5 |
| person-days per table | 0.67 to 1.5 |
| KPI definition discrepancies per KPI | about 0.28 |
| tables drafted and later removed | about 22% of the final count |
| sign-offs reopened by a consolidation | 4 of 19 |
| lines written per line that survived | about 2.2 |

What would have shortened it: decide shared versus split tables per tenant before
the first draft; ground every metric (one authority, one proof query) before
writing DDL; leave AI content tables until the renderer's contract is frozen; fix
the key strategy on day one; read what the consuming app actually fetches during
discovery.

## Patterns across both

- **Definitions cost more than screens.** On both projects the expensive rework came
  from what a number means, not from how it is drawn. Count validation contracts
  (tables, views, KPIs, sign-offs) next to UI surfaces: on Project 01 the contract
  side was much the larger, and held the surprises.
- **Another team's data is calendar risk and rework.** Waiting does not show up as
  mandays; rebuilding on the real data does.
- **Mock data is a loan.** Fast to make, repaid at every cut-over and in every label.
- **No tests moves cost into UAT**, where each fix wave needs a manual pass.
- **"Live but narrower" hides scope gaps.** Count each page as live, narrower-live
  or illustrative, and estimate the last two as separate lines.
- **Unplanned lines recur**: access and grants, a second pipeline, training
  material, handover.

## What to log next time

Effort per phase from a timesheet. Roles and who did what. A real version history
from day one. The "narrower" plan written at the start, not after delivery. The
cost of every sign-off reset and of every walkthrough artifact. Without recorded
effort a project can inform an estimate but never calibrate one.
