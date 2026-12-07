#!/usr/bin/env python3
"""Scaffold, total and validate anonymized project records for the log-project skill.

Standard library only. Reads and writes local files; nothing leaves the machine.

Usage:
    record.py new [--profile estimation/metrics.json] [--id proj-0007] [--records DIR]
    record.py timesheet FILE.csv --by COLUMN --value COLUMN --unit days|hours [--hours-per-day N]
    record.py validate FILE [FILE ...] (--terms FILE | --no-terms)
    record.py --self-test

Exit codes: 0 ok, 1 a record failed validation (or the self-test did), 2 usage error.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import tempfile
import unicodedata
from collections import defaultdict
from pathlib import Path

try:
    CONTRACT = json.loads(
        (Path(__file__).resolve().parent.parent / "assets" / "contract.json").read_text("utf-8")
    )
except (OSError, ValueError) as exc:
    sys.exit(f"error: assets/contract.json next to scripts/ is missing or unreadable ({exc})")
RECORD = CONTRACT["record"]
FACTORS = CONTRACT["factors"]
KNOWN_KEYS = {k for keys in CONTRACT["metric_groups"].values() for k in keys}
BOOKKEEPING = set(CONTRACT["metric_groups"]["bookkeeping"])
CATEGORIES = [name for _limit, name in CONTRACT["aci"]["categories"]]
ID_RE = re.compile(r"^(?:proj-\d{4}|ref-[A-Za-z0-9]+)(?:-[a-z0-9]+)*$")
WEEK_RE = re.compile(r"^W(-?\d+)$")

MONTHS = "january|february|march|april|june|july|august|september|october|november|december"
SHORT = "jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec"
# (label, pattern, is_error). Run on NFKC-casefolded text, so patterns are lower-case.
TRIPWIRES = (
    ("an e-mail address", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"), True),
    ("a URL", re.compile(r"https?://|\bwww\."), True),
    ("a home or drive path", re.compile(r"(?:/users/|/home/|\b[a-z]:\\|~/)[\w.-]+"), True),
    (
        "a calendar date",
        re.compile(
            r"\b(?:19|20)\d{2}[-/.](?:0?[1-9]|1[0-2])(?:[-/.](?:0?[1-9]|[12]\d|3[01]))?\b"
            r"|\b(?:0?[1-9]|[12]\d|3[01])[-/.](?:0?[1-9]|1[0-2])[-/.](?:19|20)\d{2}\b"
            rf"|\b\d{{1,2}}(?:st|nd|rd|th)?\s+(?:{MONTHS})\b"
            rf"|\b(?:{MONTHS})\s+\d{{1,2}}(?:st|nd|rd|th)?\b"
            rf"|\b(?:{MONTHS}|{SHORT})\.?,?\s+(?:\d{{1,2}},?\s+)?(?:19|20)\d{{2}}\b"
            rf"|\b\d{{1,2}}\s+(?:{SHORT})\.?\s+(?:19|20)\d{{2}}\b"
        ),
        True,
    ),
    ("a calendar year", re.compile(r"\b(?:199\d|20[0-3]\d)\b"), False),
    (
        "a host name (confirm it is a technology, not a client system)",
        re.compile(
            r"\b[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:com|org|net|io|ai|dev|co|app|cloud|internal"
            r"|local|corp|example|eu|de|uk|hu|fr|us|gov|edu)\b"
        ),
        False,
    ),
    ("an @handle", re.compile(r"(?<![\w.])@[a-z0-9_]{2,}"), False),
    (
        "a file name (evidence names the kind of source, not the file)",
        re.compile(r"\b[\w./-]+\.(?:csv|xlsx?|docx?|pptx?|pdf|md|txt|json|ya?ml)\b"),
        False,
    ),
    (
        "one word mixing Latin with Cyrillic or Greek letters (a look-alike spelling?)",
        re.compile(r"[a-z][\u0370-\u03ff\u0400-\u04ff]|[\u0370-\u03ff\u0400-\u04ff][a-z]"),
        False,
    ),
    ("a ticket key", re.compile(r"\b[a-z][a-z0-9]{1,9}-\d{3,}\b"), False),
)


def fold(text: str) -> str:
    """Compatibility-normalize and casefold: full-width and ligature forms fold onto plain
    letters. Letters borrowed from another script do not, so those only get a warning."""
    return unicodedata.normalize("NFKC", text).casefold()


def squeeze(text: str) -> str:
    return re.sub(r"[\s_.\-/]+", "", text)


def strings(node, path: str = "$"):
    """Every string in a JSON value, keys included, with its JSON path."""
    if isinstance(node, dict):
        for key, value in node.items():
            yield f"{path}.{key} (key)", key
            yield from strings(value, f"{path}.{key}")
    elif isinstance(node, list):
        for i, value in enumerate(node):
            yield from strings(value, f"{path}[{i}]")
    elif isinstance(node, str):
        yield path, node


def tripwire(record: dict, terms: list[str]) -> tuple[list[str], list[str]]:
    """Anonymization findings as (errors, warnings). A heuristic, not a guarantee:
    it cannot recognise a person's name or a project nickname nobody listed."""
    errors, warnings = [], []
    folded_terms = [(t, fold(t), squeeze(fold(t))) for t in terms if t.strip()]
    for path, raw in strings(record):
        if path.endswith(("record_id", "parent_id", ".week_start", ".week_end")):
            continue
        text = fold(raw)
        for term, folded, tight in folded_terms:
            if folded in text or (len(tight) >= 4 and tight in squeeze(text)):
                errors.append(f"{path}: contains the forbidden term {term!r}")
        for label, pattern, is_error in TRIPWIRES:
            hit = pattern.search(text)
            if hit:
                start = max(hit.start() - 12, 0)
                shown = text[start : hit.end() + 12].strip()
                (errors if is_error else warnings).append(f"{path}: looks like {label}: {shown!r}")
    return errors, warnings


def number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def check_range(where: str, box, need_p50: bool, errors: list[str]) -> None:
    if not isinstance(box, dict):
        errors.append(f"{where}: must be an object with p50, low, high")
        return
    vals = {k: box.get(k) for k in ("low", "p50", "high")}
    for key, value in vals.items():
        if value is not None and (not number(value) or value < 0):
            errors.append(f"{where}.{key}: must be a number >= 0 or null")
            return
    if need_p50 and vals["p50"] is None:
        errors.append(f"{where}.p50: required when the method is timesheet")
    present = [v for v in (vals["low"], vals["p50"], vals["high"]) if v is not None]
    if present != sorted(present):
        errors.append(f"{where}: needs low <= p50 <= high")


def schema(record, filename: str | None = None) -> tuple[list[str], list[str]]:
    """Structural findings as (errors, warnings), each prefixed with a JSON path."""
    errors: list[str] = []
    warnings: list[str] = []
    if not isinstance(record, dict):
        return ["$: a record is one JSON object"], []
    get = record.get

    def need(cond: bool, message: str) -> None:
        if not cond:
            errors.append(message)

    need(get("schema_version") == 1, "$.schema_version: must be 1")
    need(isinstance(get("contract_version"), str), "$.contract_version: required string")
    if (
        isinstance(get("contract_version"), str)
        and get("contract_version") != CONTRACT["contract_version"]
    ):
        warnings.append(
            f"$.contract_version: {get('contract_version')!r} is not this contract "
            f"({CONTRACT['contract_version']!r}); the record cannot be used for calibration"
        )
    rid = get("record_id")
    need(isinstance(rid, str) and bool(ID_RE.match(rid)), "$.record_id: use proj-NNNN (or ref-X)")
    if filename and isinstance(rid, str) and Path(filename).stem != rid:
        errors.append(f"$.record_id: {rid!r} must equal the file name {Path(filename).name!r}")
    parent = get("parent_id")
    need(
        parent is None or (isinstance(parent, str) and bool(ID_RE.match(parent)) and parent != rid),
        "$.parent_id: null, or the record_id of another record this one is a sub-phase of",
    )
    need(get("anonymized") is True, "$.anonymized: set true once names, dates and links are gone")
    need(
        get("status") in RECORD["statuses"],
        "$.status: delivered (the effort covers the whole measured scope) or in_flight",
    )
    need(
        isinstance(get("archetype"), str) and 0 < len(get("archetype").strip()) <= 200,
        "$.archetype: one generic line, 1-200 characters",
    )
    stack = get("stack")
    need(
        isinstance(stack, list)
        and bool(stack)
        and all(isinstance(s, str) and s.strip() for s in stack),
        "$.stack: non-empty list of generic technology names",
    )

    metrics = get("metrics")
    if not isinstance(metrics, dict) or not metrics:
        errors.append("$.metrics: object of metric key -> {value, source}")
    else:
        unknown = []
        for key, item in metrics.items():
            where = f"$.metrics.{key}"
            if not isinstance(item, dict) or "value" not in item:
                errors.append(f"{where}: must be an object with value and source")
                continue
            if item.get("source") not in RECORD["sources"]:
                errors.append(f"{where}.source: one of {', '.join(RECORD['sources'])}")
            if item.get("source") == "stated" and not str(item.get("rule") or "").strip():
                warnings.append(f"{where}: a stated value should carry its counting rule")
            if key not in KNOWN_KEYS:
                unknown.append(key)
        if unknown:
            warnings.append(
                "$.metrics: keys outside the contract are kept but never compared: "
                + ", ".join(sorted(unknown)[:8])
            )

    scores = get("scores")
    if scores is not None:
        if not isinstance(scores, dict):
            errors.append("$.scores: object or omitted")
        else:
            units = scores.get("scope_units")
            need(
                units is None or (number(units) and units >= 0), "$.scores.scope_units: number >= 0"
            )
            aci = scores.get("aci")
            need(aci is None or (number(aci) and 0 <= aci <= 100), "$.scores.aci: 0-100 or null")
            need(
                scores.get("category") is None or scores.get("category") in CATEGORIES,
                f"$.scores.category: one of {', '.join(CATEGORIES)} or null",
            )

    for i, row in enumerate(get("timeline") or []):
        where = f"$.timeline[{i}]"
        if not isinstance(row, dict):
            errors.append(f"{where}: must be an object")
            continue
        need(
            row.get("phase") in RECORD["phases"],
            f"{where}.phase: one of {', '.join(RECORD['phases'])}",
        )
        weeks = [WEEK_RE.match(str(row.get(k, ""))) for k in ("week_start", "week_end")]
        if not all(weeks):
            errors.append(
                f"{where}: week_start and week_end are relative weeks such as W-1, W0, W3"
            )
        elif int(weeks[0].group(1)) > int(weeks[1].group(1)):
            errors.append(f"{where}: week_start is after week_end")
        for kind in row.get("evidence") or []:
            need(
                kind in RECORD["evidence_types"],
                f"{where}.evidence: {kind!r} is not an evidence type",
            )

    effort = get("effort")
    if not isinstance(effort, dict):
        errors.append("$.effort: required object (method not_recorded when nothing is known)")
    else:
        method, actuals = effort.get("method"), effort.get("actuals_available")
        total = effort.get("total_mandays")
        need(method in RECORD["methods"], f"$.effort.method: one of {', '.join(RECORD['methods'])}")
        need(isinstance(actuals, bool), "$.effort.actuals_available: true or false")
        if actuals is True and method not in ("timesheet", "mixed"):
            errors.append("$.effort: actuals_available is true only for method timesheet or mixed")
        if method == "timesheet" and actuals is not True:
            errors.append("$.effort: method timesheet means actuals_available is true")
        if method == "not_recorded":
            need(total is None, "$.effort.total_mandays: must be null when method is not_recorded")
        elif method in RECORD["methods"]:
            check_range("$.effort.total_mandays", total, method == "timesheet", errors)
        phase_sum = 0.0
        for i, phase in enumerate(effort.get("phases") or []):
            where = f"$.effort.phases[{i}]"
            if not isinstance(phase, dict) or not str(phase.get("name") or "").strip():
                errors.append(f"{where}: needs a name")
                continue
            check_range(where, phase, False, errors)
            phase_sum += phase.get("p50") or 0 if number(phase.get("p50")) else 0
        p50 = total.get("p50") if isinstance(total, dict) else None
        if number(p50) and phase_sum and abs(phase_sum - p50) > max(0.01 * p50, 0.05):
            message = f"$.effort.phases: p50 values add up to {phase_sum:g}, total is {p50:g}"
            (errors if method == "timesheet" else warnings).append(message)

    for key, count in (get("factors") or {}).items():
        where = f"$.factors.{key}"
        if key not in FACTORS:
            errors.append(f"{where}: unknown factor; known: {', '.join(FACTORS)}")
        elif not isinstance(count, int) or isinstance(count, bool) or count < 0:
            errors.append(f"{where}: a count >= 0 (0 means verified absent)")
        elif not FACTORS[key]["per_count"] and count > 1:
            errors.append(f"{where}: this factor is present (1) or absent (0)")
    for key, count in (get("deferrals") or {}).items():
        if key not in RECORD["deferral_kinds"] or not isinstance(count, int) or count < 0:
            errors.append(
                f"$.deferrals.{key}: kinds are {', '.join(RECORD['deferral_kinds'])}, counts >= 0"
            )
    conf = get("confidence")
    if not isinstance(conf, dict) or any(
        conf.get(k) not in RECORD["levels"] for k in ("metrics", "effort")
    ):
        errors.append("$.confidence: needs metrics and effort, each high, medium or low")
    need(isinstance(get("caveats"), list), "$.caveats: a list (empty if there are none)")
    if isinstance(get("measurement"), dict) and get("measurement").get("scope_reviewed") is False:
        warnings.append("$.measurement.scope_reviewed: the scope counts were never reviewed")
    return errors, warnings


def calibration_block(record: dict) -> str:
    """Why a record cannot calibrate an estimate, or "" when it can."""
    if record.get("contract_version") != CONTRACT["contract_version"]:
        return "made under another contract version"
    if record.get("parent_id"):
        return "a sub-phase, not a project of its own"
    if record.get("status") != "delivered":
        return "not delivered yet, so the effort is partial"
    if (record.get("effort") or {}).get("method") not in RECORD["calibration_methods"]:
        return "no timesheet actuals"
    return ""


def derive_factors(m: dict) -> dict:
    """Factor counts a measured profile settles on its own; the rest stay unknown."""
    out = {}
    if m.get("ci_system_count") is not None:
        out["extra_ci_system"] = max(m["ci_system_count"] - 1, 0)
    if m.get("platform_target_count"):
        out["extra_environment"] = max(m["platform_target_count"] - 3, 0)
    if m.get("ui_components_cc_gt_50") is not None:
        out["large_ui_component"] = m["ui_components_cc_gt_50"]
    tests, gate = m.get("test_file_count"), m.get("automated_test_gate")
    if tests == 0 and gate is False:
        out["no_test_gate"] = 1
    elif tests and gate:
        out["no_test_gate"] = 0  # tests without a gate, or a gate without tests, stay unknown
    if m.get("route_module_concentration") is not None and (m.get("api_route_count") or 0) >= 20:
        out["monolithic_routes"] = int(m["route_module_concentration"] > 0.5)
    return out


def next_id(folder: Path) -> str:
    taken = [int(p.stem[5:9]) for p in folder.glob("proj-[0-9][0-9][0-9][0-9]*.json")]
    return f"proj-{max(taken, default=0) + 1:04d}"


def new_record(profile: dict, record_id: str) -> dict:
    m = profile["metrics"]
    scope = profile.get("scope", {})
    metrics = {}
    for key, value in m.items():
        if value is None or key in BOOKKEEPING:
            continue
        counted = scope.get(key, {})
        metrics[key] = {"value": value, "source": counted.get("source", "measured")}
        if metrics[key]["source"] == "stated" and counted.get("rule"):
            metrics[key]["rule"] = counted["rule"]
    scores = profile.get("scores", {})
    label = str(profile.get("confidence", {}).get("label", "low")).lower()
    return {
        "schema_version": 1,
        "contract_version": CONTRACT["contract_version"],
        "record_id": record_id,
        "parent_id": None,
        "anonymized": False,
        "status": None,
        "archetype": "",
        "project_type": [],
        "stack": [],
        "has_tests": bool(m.get("test_file_count")),
        "metrics": metrics,
        "scores": {
            "scope_units": scores.get("scope_units"),
            "aci": scores.get("aci"),
            "category": scores.get("category"),
            "confidence": profile.get("confidence", {}).get("score"),
        },
        "measurement": {
            "tool": f"{profile['tool']['name']} {profile['tool']['version']}",
            "scope_reviewed": profile.get("review", {}).get("scope_reviewed"),
        },
        "timeline": [],
        "effort": {
            "unit": "mandays",
            "method": "not_recorded",
            "actuals_available": False,
            "total_mandays": None,
            "phases": [],
            "covers": "",
        },
        "factors": derive_factors(m),
        "team": {"build_fte_avg": None, "roles": [], "client_recurring_participants": None},
        "plan": {"planned_working_days": None, "actual_working_days": None},
        "drivers": {"blew_up": [], "cheap": []},
        "deferrals": {},
        "confidence": {
            "metrics": label if label in RECORD["levels"] else "low",
            "effort": "low",
            "reasons": [],
        },
        "caveats": [],
    }


def timesheet(path: Path, by: str, value: str, unit: str, hours_per_day: float | None) -> dict:
    """Totals of a CSV column per group, in mandays. Only the group column is echoed."""
    if unit == "hours" and not hours_per_day:
        raise ValueError("--unit hours needs --hours-per-day (the project's own working day)")
    totals: dict[str, float] = defaultdict(float)
    with path.open(newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        missing = {by, value} - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"no column {', '.join(sorted(missing))}; found: {reader.fieldnames}")
        for line, row in enumerate(reader, start=2):
            try:
                totals[(row[by] or "").strip()] += float((row[value] or "0").replace(",", "."))
            except ValueError:
                raise ValueError(f"line {line}: {value} is not a number: {row[value]!r}") from None
    div = hours_per_day if unit == "hours" else 1.0
    groups = {k: round(v / div, 2) for k, v in totals.items()}
    return {
        "unit": "mandays",
        "by": by,
        "groups": groups,
        "total": round(sum(totals.values()) / div, 2),
    }


def cmd_new(args) -> int:
    blank = {
        "tool": {
            "name": "no analyzer",
            "version": "-",
            "contract_version": CONTRACT["contract_version"],
        },
        "metrics": {},
    }
    try:
        profile = json.loads(Path(args.profile).read_text("utf-8")) if args.profile else blank
        version = profile["tool"]["contract_version"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"error: {args.profile} is not a metrics profile ({exc})", file=sys.stderr)
        return 2
    if version != CONTRACT["contract_version"]:
        print(
            f"error: the profile was made under contract {version!r}; measure again",
            file=sys.stderr,
        )
        return 2
    folder = Path(args.records)
    record_id = args.id or next_id(folder)
    if not ID_RE.match(record_id):
        print("error: --id must look like proj-0007", file=sys.stderr)
        return 2
    target = folder / f"{record_id}.json"
    if target.exists():
        print(f"error: {target} already exists; pick another --id", file=sys.stderr)
        return 2
    folder.mkdir(parents=True, exist_ok=True)
    record = new_record(profile, record_id)
    target.write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8")
    known = ", ".join(f"{k}={v}" for k, v in record["factors"].items()) or "none"
    asked = [k for k in FACTORS if k not in record["factors"]]
    print(f"wrote {target} with {len(record['metrics'])} metrics")
    print(f"factors settled by the profile: {known}")
    print("still to fill: archetype, stack, timeline, effort, team, plan, drivers, deferrals,")
    print("  confidence.reasons, caveats; then set anonymized to true and run validate")
    print("factors to answer for what actually happened (omit when unknown; 0 = verified absent):")
    for key in asked:
        print(f"  {key}: {FACTORS[key]['ask']}")
    return 0


def cmd_timesheet(args) -> int:
    try:
        total = timesheet(Path(args.file), args.by, args.value, args.unit, args.hours_per_day)
        print(json.dumps(total, indent=1))
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


def cmd_validate(args) -> int:
    if not args.terms and not args.no_terms:
        print(
            "error: pass --terms FILE (client, product, people and system names, one per line, "
            "kept out of version control) or --no-terms to confirm there is no such list",
            file=sys.stderr,
        )
        return 2
    try:
        terms = Path(args.terms).read_text("utf-8").splitlines() if args.terms else []
    except OSError as exc:
        print(f"error: cannot read the terms file ({exc})", file=sys.stderr)
        return 2
    failed = False
    for name in args.files:
        try:
            record = json.loads(Path(name).read_text("utf-8"))
        except (OSError, ValueError) as exc:
            print(f"FAIL {name}\n  error: not readable JSON ({exc})")
            failed = True
            continue
        errors, warnings = schema(record, name)
        leak_errors, leak_warnings = (
            tripwire(record, terms) if isinstance(record, dict) else ([], [])
        )
        errors += leak_errors
        warnings += leak_warnings
        failed = failed or bool(errors)
        print(
            f"{'FAIL' if errors else 'OK'} {name}: {len(errors)} error(s), {len(warnings)} warning(s)"
        )
        for line in errors:
            print(f"  error: {line}")
        for line in warnings:
            print(f"  warning: {line}")
        if isinstance(record, dict) and not errors:
            why = calibration_block(record)
            print(
                "  calibration: "
                + (f"context only ({why})" if why else "counts as a calibration record")
            )
    if not args.terms:
        print(
            "note: no forbidden-terms list was used; names of clients and people were not checked"
        )
    return 1 if failed else 0


def self_test() -> int:
    good = {
        "schema_version": 1,
        "contract_version": CONTRACT["contract_version"],
        "record_id": "proj-0042",
        "parent_id": None,
        "anonymized": True,
        "status": "delivered",
        "archetype": "internal booking tool, rebuild",
        "stack": ["react", "node", "postgres"],
        "metrics": {"production_sloc": {"value": 4100, "source": "measured"}},
        "scores": {"scope_units": 88.5, "aci": 31.2, "category": "Simple", "confidence": 80},
        "timeline": [
            {
                "phase": "build",
                "week_start": "W1",
                "week_end": "W4",
                "key_events": "core flows",
                "evidence": ["git_history"],
            }
        ],
        "effort": {
            "unit": "mandays",
            "method": "timesheet",
            "actuals_available": True,
            "total_mandays": {"p50": 40, "low": 40, "high": 40},
            "phases": [{"name": "build", "p50": 40, "low": 40, "high": 40, "basis": "timesheet"}],
        },
        "factors": {"no_test_gate": 0, "extra_environment": 2},
        "confidence": {"metrics": "high", "effort": "high", "reasons": []},
        "caveats": [],
    }
    assert schema(good, "proj-0042.json") == ([], []), schema(good, "proj-0042.json")
    assert tripwire(good, ["Acme Corp"]) == ([], []), tripwire(good, ["Acme Corp"])
    assert calibration_block(good) == ""
    assert "partial" in calibration_block({**good, "status": "in_flight"})
    bad = json.loads(json.dumps(good))
    # full-width "ACME", written as escapes so the source stays unambiguous to read
    bad["archetype"] = "\uff21\uff23\uff2d\uff25-corp booking tool"
    bad["caveats"] = [
        "kickoff slipped to 3 March",
        "ask jo@client.example",
        "see /Users/jo/plan.xlsx",
    ]
    bad["effort"]["method"] = "estimated"
    bad["timeline"][0]["week_start"] = "2026-W10"
    bad["factors"]["made_up"] = 1
    errors, _warnings = schema(bad, "other.json")
    leaks, _ = tripwire(bad, ["Acme Corp"])
    assert len(errors) == 4, errors  # file name, actuals/method, week format, unknown factor
    assert len(leaks) == 4, leaks  # the term, a date, an e-mail, a home path
    with tempfile.TemporaryDirectory() as tmp:
        sheet = Path(tmp) / "t.csv"
        sheet.write_text("phase,who,hours\nbuild,a,12\nbuild,b,4\nuat,a,6.5\n", encoding="utf-8")
        got = timesheet(sheet, "phase", "hours", "hours", 8)
        assert got["groups"] == {"build": 2.0, "uat": 0.81} and got["total"] == 2.81, got
        assert timesheet(sheet, "phase", "hours", "days", None)["total"] == 22.5
        assert next_id(Path(tmp)) == "proj-0001"
    profile = {
        "tool": {"name": "measure.py", "version": "1.0.0", "contract_version": CONTRACT["contract_version"]},
        "metrics": {"production_sloc": 900, "test_file_count": 0, "automated_test_gate": False,
                    "ci_system_count": 2, "platform_target_count": 5, "external_integration_count": 2,
                    "control_flow_coverage": 1.0, "p95_cyclomatic": None},
        "scope": {"external_integration_count": {"value": 2, "source": "stated", "rule": "SaaS only"}},
        "scores": {"scope_units": 12.5, "aci": None, "category": None},
        "confidence": {"score": 70, "label": "Medium"},
        "review": {"scope_reviewed": True},
    }  # fmt: skip
    made = new_record(profile, "proj-0001")
    assert made["factors"] == {"extra_ci_system": 1, "extra_environment": 2, "no_test_gate": 1}, (
        made["factors"]
    )
    assert set(made["metrics"]) == {"production_sloc", "test_file_count", "automated_test_gate",
                                    "ci_system_count", "platform_target_count", "external_integration_count"}  # fmt: skip
    assert made["metrics"]["external_integration_count"]["rule"] == "SaaS only"
    assert schema(made, "proj-0001.json")[0], "an unfilled skeleton must not validate"
    print("self-test ok")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Scaffold, total and validate project records.")
    ap.add_argument("--self-test", action="store_true")
    sub = ap.add_subparsers(dest="command")
    new = sub.add_parser("new", help="start a record from a metrics profile")
    new.add_argument("--profile", help="estimation/metrics.json; omit when no code was measured")
    new.add_argument("--id", help="proj-NNNN; the next free id by default")
    new.add_argument("--records", default="estimation/records", help="records folder")
    sheet = sub.add_parser("timesheet", help="total a CSV column per group, in mandays")
    sheet.add_argument("file")
    sheet.add_argument("--by", required=True, help="column to group by, for example phase")
    sheet.add_argument("--value", required=True, help="column holding hours or days")
    sheet.add_argument(
        "--unit", required=True, choices=("days", "hours"), help="what the value column holds"
    )
    sheet.add_argument(
        "--hours-per-day", type=float, help="length of a working day, for --unit hours"
    )
    val = sub.add_parser("validate", help="check structure and scan for identifying text")
    val.add_argument("files", nargs="+")
    val.add_argument("--terms", help="file of forbidden terms, one per line")
    val.add_argument("--no-terms", action="store_true", help="confirm there is no terms list")
    args = ap.parse_args()
    if args.self_test:
        return self_test()
    handlers = {"new": cmd_new, "timesheet": cmd_timesheet, "validate": cmd_validate}
    if args.command not in handlers:
        ap.print_usage(sys.stderr)
        return 2
    return handlers[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
