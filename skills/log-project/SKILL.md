---
name: log-project
description: Writes one anonymized JSON project record into estimation/records/ with metrics and effort actuals, or validates one for schema errors, names and dates. Use when asked to log or record a delivered project, capture its actuals or final hours, or check a record before committing or sharing it. Not for effort estimates or plan checks, measuring code, similarity ranking, or anonymizing other files.
license: MIT
argument-hint: "[record-id or path]"
---

# log-project

Writes one record per project into `estimation/records/`, in a fixed shape that a
script validates. Recorded effort is the only thing that can ever tune an
estimate, and it is the field most often missing, invented or mislabelled. This
skill keeps three failures out of the dataset: effort presented as actuals when it
was reconstructed, numbers without a source or rule, and names or dates left in.

## When NOT to use

- Producing an estimate, a range or a plan check.
- Measuring a codebase, or ranking and comparing records: the `estimate-project`
  skill.
- Anonymizing anything other than a project record; logging hours; reporting.

## First: which job is it?

- **Check a record** ("validate", "is this safe to commit or share"): run only the
  `validate` command of step 5, report every finding with its JSON path, and **do
  not change the file** unless asked to fix it.
- **Update a record** (actuals arrived, a correction): edit that file, keep its
  `record_id`, then run step 5. Never create a second record for the same project.
- **Create a record**: steps 1 to 6.

## Workflow

1. **Collect the sources**: the measured profile (`estimation/metrics.json`), the
   effort source, the plan or scope document, retro or meeting notes. If code
   exists but no profile does, have it measured with the `estimate-project`
   skill first; never write `source: measured` by hand, and without that skill
   scaffold with no `--profile`. Find where the effort number comes from: if the
   request or the files say, use that. Ask only when nothing says. With nobody to
   ask, the effort is `not_recorded`.

   Decide two things now. Is this the whole project or one phase, repository or
   team of a larger one? A part gets `parent_id`. Is it `delivered` or `in_flight`?

2. **Scaffold.** `--id` when the user named a record or a path; otherwise the
   script takes the next free `proj-NNNN`:

   ```bash
   python3 "${CLAUDE_SKILL_DIR}/scripts/record.py" new --profile estimation/metrics.json --id <proj-NNNN>
   ```

   (`scripts/record.py` sits in this skill's folder if that variable is not set.)
   It copies the measured metrics with their sources, settles the factors the
   profile can settle and prints what is left. With no code to measure, omit
   `--profile` and add only metrics a document supports.

3. **Total the effort with the script, never in your head.** Read the CSV header
   first, then name the columns and the unit as they are:

   ```bash
   python3 "${CLAUDE_SKILL_DIR}/scripts/record.py" timesheet <file.csv> --by <group column> \
     --value <number column> --unit <days|hours> [--hours-per-day <n>]
   ```

   `--hours-per-day` is the project's own working day; ask if it is not stated.
   Put the result into `effort.total_mandays` as `{"p50": n, "low": n, "high": n}`
   (all three equal for a timesheet) and one entry per group into `effort.phases`
   as `{"name", "p50", "low", "high", "basis"}`. Then set `effort.method`:
   `timesheet` only when every total came from this command. Otherwise
   `reconstructed_from_artifacts` with the derivation in `basis`, `estimated`, or
   `not_recorded` with a `null` total. Never fill a gap with a plausible number.

4. **Fill the rest** from the documents, not from memory. Required: `status`,
   `archetype`, `stack` (a list), `confidence` with `metrics` and `effort` levels,
   `caveats` (a list, may be empty). Then what the sources support: `timeline` in
   relative weeks (`W1` is the build kickoff week; phases from the fixed
   vocabulary), `factors` that actually applied, `team` as counts and role types,
   `plan`, `drivers`, `deferrals`, driver metrics. Leave a factor out when the
   sources do not settle it; `0` means checked and absent.

5. **Anonymize, then validate.** List every client, product, person, system and
   environment name found in the sources in a terms file **outside the repository
   or under a gitignored path**, never beside the records. Then:

   ```bash
   python3 "${CLAUDE_SKILL_DIR}/scripts/record.py" validate <record.json> --terms <terms file>
   ```

   Fix every error and rerun. When the only error left is `$.anonymized`, set it
   to `true` and run once more: it must print `OK`. Read each warning and decide:
   a host-name warning on a technology name is fine, one on a client system is a
   leak. Use `--no-terms` only when the list was built and is empty, and say so.

6. **Report**: the record path; the effort method; the validator's calibration
   line, quoted; what stayed unknown; each warning you accepted and why.

## Gotchas

- **Unknown is not zero.** A factor left out means nobody checked; `0` means it
  was checked and absent. A later estimate credits only the second.
- **A sub-phase is not a project**, and an in-flight project's timesheet is partial.
  Neither counts for calibration; the validator says so.
- **Reconstructed effort stays labelled.** Elapsed weeks times team size is a
  reconstruction, even when it is the best number available.
- **The scan is a tripwire.** It cannot know a person's name or a nickname that is
  not in the terms file, a letter borrowed from another alphabet only draws a
  warning, and a stack plus a metric vector can identify an engagement to an
  insider. Whether a record is committed or shared is the owner's decision.
- **No dates, links or file names anywhere.** Not in `key_events`, not in `basis`,
  not in `caveats`. Week numbers, and the kind of source ("timesheet export").
- **Records made under another contract version** validate with a warning and are
  ignored later. Re-measure rather than editing numbers to fit.

## Bundled files

- `scripts/record.py` — `new`, `timesheet`, `validate`; `--self-test` checks them.
- `references/record-format.md` — every field, the effort-method table, the factor
  list, driver metric keys and the anonymization rules. Read it before filling a
  record and when a validator message is unclear.
- `assets/contract.json` — enumerations, factor names and metric keys shared with
  the `estimate-project` skill. Read-only.
