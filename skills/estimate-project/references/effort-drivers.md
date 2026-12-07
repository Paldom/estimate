# Effort drivers

What to ask before estimating and the nine factors the script applies. Factor
values and unit sizes are read from `assets/contract.json`; this file explains them.

**Contents:** [Factors](#factors) · [Checklist](#pre-estimate-checklist) ·
[Early warnings](#early-warnings) · [Line items](#line-items)

## Factors

Each factor is **present** (with a count), **absent**, or **unknown**. Present and
absent need evidence: an artifact, a measurement, or who said it. Unknown is the
default and moves nothing. Grades: [O] observed on a reference project's history,
[P] proposed starting value. None is fitted.

| Factor | Effect | Grade | Present when |
|---|---|---|---|
| `data_dependency` | ×1.15 each, capped at ×1.5 | O | a major data dependency owned by another team gates screens or features; count them |
| `contested_definitions` | ×1.2 | O | three or more headline metric definitions are still disputed at kickoff |
| `no_test_gate` | ×1.15, and a rework reserve | O | no automated tests gate merges, so UAT is the regression plan |
| `extra_ci_system` | ×1.1 each | O | CI systems beyond the first that must stay in parity |
| `extra_environment` | ×1.05 each | O | deployment environments beyond three |
| `monolithic_routes` | ×1.05 | O | one route module holds most routes, or a mock API is kept in lockstep with the real one |
| `platform_change` | +5 to 8 mandays each | O | a platform tier or auth model change is expected mid-build |
| `type_mapping_audit` | +2 to 4 mandays | P | the data driver returns numerics or dates in a shape the app must convert everywhere |
| `large_ui_component` | +1 to 2 mandays each | P | a UI component with cyclomatic complexity over 50 must change |

A measured profile settles four of them without asking: extra CI systems, extra
environments, large UI components, and the test gate (plus route concentration at
20 routes or more). A statement from the user overrides a measured state. Where
the script leaves one of them unknown, the profile was ambiguous (test files but no
CI in the repository, say): it stays unknown until a person answers, so do not
pass a flag on the profile's own numbers.

Not factors, but say them when they apply: a compressed schedule with handover
added late is a reason to re-plan, not to multiply; weeks with work outside version
control make commit counts useless for those weeks.

## Pre-estimate checklist

Ask what the documents do not answer. Every answer either sets a factor, changes a
scope count, or widens the range.

Scope
1. How many routes, screens, tables and entities, and by what counting rule?
2. Which screens are in the first milestone, and which are parked?
3. How many external integrations, and which of them are identity flows?

Data
4. Which datastores and schemas does the app read and write, and who owns each?
5. Which items wait on another team's data or schema change, and until when?
6. How many numeric, currency, date or time-zone columns need explicit handling?
7. Is anything on screen fed by a gap table, mock or seed, and when does it go live?

Delivery
8. How many environments and deploy targets, and by when?
9. How many CI systems, and which one is authoritative?
10. How many feedback rounds, UAT days and reviewers?
11. Who decides when two stakeholders disagree on a number?
12. Where does handover sit in the plan, and what does it need?

Quality
13. Is there an automated test strategy? If not, what replaces it and who runs it?
14. Are lint, type-check and format gates required in CI?
15. Which functions or components are already known to be very large?

Platform and risk
16. Is a platform tier, auth model or product version likely to change mid-build?
17. Which permissions and grants are needed, and who can give them?
18. Is the scope signed, and is the design still changing?

## Early warnings

Visible before any code, and each preceded heavy rework on a reference project:

- no signed scope, or a stakeholder calling the design "still iterating";
- questions without an owner, or a gap list that is not shrinking;
- headline numbers nobody has defined the same way twice;
- a feature that needs a feed no team owns;
- a time estimate in the scope document built from features, not from screens,
  tables and integrations.

Report each one that applies as a named risk. They change no number: the script has
no input for them, and adjusting the range by feel is the habit this method replaces.

## Line items

An independent cross-check, built bottom-up and compared with the range by the
script (`--item label:count:size`). Sizes: **S** 0.25 to 0.5 mandays, **M** 1 to 2,
**L** 3 to 5. The sizes are uncalibrated; the source material gives L only as
"3 or more", and 5 is this skill's cap for arithmetic.

| Item | Size | Notes |
|---|---|---|
| data-backed page with filters, drill and states | M | times the drill levels it must honour |
| page with a new calculation or a new chart kind | M | on top of the page itself |
| serving table (DDL, keys, sync, view, lineage, sign-off) | M | L when the source is another team's and not yet promoted |
| KPI including validation against live data | M | plus M per app-side calculation, S per rounding or floor rule |
| business unit or product line | S | M to L with its own source or a mock layer |
| review round including rework | M | critical findings are M to L each: they change contracts |
| AI-generated surface (job, grants, guardrails, evaluation) | L | placeholder text is cheap; the switch to generated text is not |
| deploy path needing a person to log in | S | half a day to a day of unplanned time each |
| tutorial or walkthrough module, per language | M | routinely missing from plans |
| change request after sign-off | S to L | cosmetic S; a new rule or new feed M to L; estimate the mix from the first 10 to 20 |

A cross-check that lands outside the range is a finding: either scope is missing
from the counts, or the class does not fit. Report both figures. The script's range
stays the planning figure; do not average the two or pick the one you prefer.
