# Comparison method

How `scripts/compare.py` decides which logged projects resemble a profile, how to
read its output, and what it cannot tell you.

**Contents:** [Inputs](#inputs) · [Similarity](#similarity) ·
[Reading the result](#reading-the-result) · [Reference class](#reference-class) ·
[Reference records](#reference-records) · [Limits](#limits) · [Sources](#sources)

## Inputs

- **Profile.** `estimation/metrics.json` from the analyzer, or for planned work a
  flat JSON of the counts you can state, using the contract's metric keys:

  ```json
  {"api_route_count": 40, "ui_screen_or_page_count": 12,
   "db_table_or_collection_count": 20, "external_integration_count": 3,
   "datastore_count": 1, "platform_target_count": 3, "prc_feedback_rounds": 3}
  ```

  Only state counts that a scope document or a person supports. A guessed count
  finds a neighbour for the guess.
- **Records.** One JSON file per project in `estimation/records/`, in the record
  format. Metric values may be bare numbers or `{value, source}` objects.

## Similarity

1. Only metric keys listed in `assets/contract.json` are compared. Bookkeeping keys
   and keys outside the contract are ignored.
2. A key counts when both sides have a number and at least one is non-zero. Two
   zeros say nothing ("neither project has scheduled jobs") and are skipped.
   Booleans compare as 0 and 1.
3. Per key: `d = |a − b| / max(|a|, |b|)`. 0 is equal, 0.5 means one value is half
   the other, 1 means one side is zero.
4. Per group (size, control flow, architecture, scope, maintainability, data,
   platform, delivery, gates, and the driver groups): the mean `d` of its keys.
5. `similarity = 1 − mean of the group means`, over groups with at least one key.

Averaging per group is deliberate. Size has thirteen keys that rise and fall
together; without grouping, two projects of equal size would look alike however
different their scope and structure.

A record needs at least 5 shared keys to be ranked. With fewer it is listed as not
comparable. Being ranked is not the same as being in the reference class; see below.

## Reading the result

- **Similarity** near 1 means the shared metrics nearly match. 0.5 means the
  group-averaged relative difference is one half. That can be every shared metric
  off by a factor of two, or half the groups equal and the other half sharing
  nothing, which is why the group scores matter.
- **Shared metrics** is the evidence behind the number. 30 shared keys at 0.8 is
  stronger than 6 shared keys at 0.9.
- **By group** shows where the likeness is. Size 0.99 with scope 0.35 is a
  different kind of system that happens to be as large.
- **Closest / most different** name the keys behind the score, so the match can be
  explained and challenged.
- **What blew up / what was cheap / deferred** is what that project recorded. It is
  a list of questions to ask about the new project, not a forecast.
- **Timesheet actuals** says whether that record can calibrate an estimate. A
  record without them is still a valid neighbour for lessons.

## Reference class

The script decides class membership; the report repeats it. A ranked record is in
the reference class when all three hold:

- similarity is 0.5 or higher;
- at least 10 metrics are shared, so a record that matches on a handful of size
  metrics cannot qualify, however high it scores;
- the scope group was compared and its similarity is 0.5 or higher, because scope
  is what effort is scaled on.

Every ranked record carries `not_in_class`: empty for a member, otherwise the reason.

- **Calibration candidates** are the class members that are delivered and have
  timesheet actuals. Only those can calibrate an estimate. The others are neighbours
  for lessons.
- When no record qualifies, there is no reference class. Say so. Promoting the
  least-bad record hides that an estimate would be an extrapolation.
- A sub-phase record (`parent_id` set) is never in the class, however well it
  matches. It describes part of a project; its parent is the data point.
- A record made under another `contract_version` is not comparable: the same key
  was counted by different rules.
- Metrics do not carry everything. If the **user** states a difference the metrics
  cannot show (another team, another delivery model), keep that record out with
  `--drop <id>="<who said what>"`; the reason is written to the output. A field
  that is merely missing is not a difference. Never drop a record on a guess.

The class is a candidate set. What those projects cost, and what that implies for
this one, is worked out by the effort estimate, not here. That split follows
reference class forecasting: first choose similar past projects, then look at how
they actually turned out, instead of reasoning from the new project's plan alone.

## Reference records

`assets/reference-records/` holds three anonymized records to start from when a
team has logged nothing yet:

| File | What it is |
|---|---|
| `ref-A.json` | an enterprise data app taken from prototype to pilot; code metrics, scope counts, delivery history, effort reconstructed from elapsed weeks |
| `ref-01.json` | an analytics dashboard with a serving schema and field-level lineage; product, data, governance and process metrics; no effort recorded |
| `ref-01-schema.json` | the schema-contract phase of `ref-01`, measured from version history; a sub-phase |

They are context, not calibration: none has timesheet actuals. They come from one
team's projects in one stack, so a match with them says "this resembles that
project", not "this is typical". Copy them into `estimation/records/` only when the
user wants a baseline, and tell the user they are there.

## Limits

- A handful of records is anecdote. The ranking is exact; what it means is not.
- Metrics describe the system and the delivery, not the people. Two similar
  profiles can come from very different teams.
- Records measured by different analyzers under the same contract version can still
  differ in practice. Prefer records measured with the bundled analyzer.
- Driver metrics are recorded by hand and are often missing on one side. Fewer
  shared keys means a weaker match, which is why the count is shown.

## Sources

- B. Flyvbjerg, "From Nobel Prize to Project Management", Project Management
  Journal 37(3), 2006, doi:10.1177/875697280603700302 (preprint:
  <https://arxiv.org/abs/1302.3642>) — the three steps of reference class
  forecasting. Its evidence base is transport infrastructure, not software.
- D. Kahneman, A. Tversky, "Intuitive Prediction", TIMS Studies in Management
  Science 12, 1979 — the original corrective procedure.
- The similarity measure, the grouping and the three class thresholds are this
  repository's own choices, not a published standard.
