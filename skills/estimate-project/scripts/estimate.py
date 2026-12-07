#!/usr/bin/env python3
"""Turn scope units and logged projects into a manday planning range.

Part of the estimate-project skill. Standard library only; reads local JSON and
writes one JSON file. All arithmetic lives here so that it is done once, the same
way, and can be checked.

Usage:
    estimate.py range (--profile FILE | --counts FILE | --scope-units N)
                      [--records DIR] [--use ID,ID --use-reason TEXT]
                      [--present NAME[:COUNT]=EVIDENCE ...] [--absent NAME=EVIDENCE ...]
                      [--item LABEL:COUNT:SIZE ...] [--fte N] [--phases]
                      [--allow-unreviewed] [--out estimation/estimate.json]
    estimate.py check [--estimate estimation/estimate.json] (--mandays N | --weeks N --fte N)
    estimate.py --self-test

`range` never sees a stated plan or budget: `check` compares one with a range that
is already written. Exit codes: 0 ok, 1 self-test failure, 2 usage or input error.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import tempfile
from pathlib import Path

try:
    CONTRACT = json.loads(
        (Path(__file__).resolve().parent.parent / "assets" / "contract.json").read_text("utf-8")
    )
except (OSError, ValueError) as exc:
    sys.exit(f"error: assets/contract.json next to scripts/ is missing or unreadable ({exc})")
WEIGHTS = CONTRACT["scope_weights"]
FACTORS = CONTRACT["factors"]
TIERS = CONTRACT["tiers"]
ANCHOR = CONTRACT["anchor"]


class InputError(Exception):
    """A problem with what the caller passed in; the message is for the user."""


def md(value: float) -> str:
    """Mandays, always with one decimal, so 95 and 95.0 are never two answers."""
    return f"{value:.1f}"


# --- factors ---------------------------------------------------------------------
def multiplier(name: str, count: int) -> float:
    spec = FACTORS[name]
    if count <= 0:
        return 1.0
    value = spec["value"] ** (count if spec["per_count"] else 1)
    return min(value, spec.get("cap", value))


def additive(name: str, count: int) -> tuple[float, float, float]:
    """(low, mid, high) mandays a present additive factor contributes."""
    spec = FACTORS[name]
    n = max(count, 0) if spec["per_count"] else min(max(count, 0), 1)
    return spec["low"] * n, (spec["low"] + spec["high"]) / 2 * n, spec["high"] * n


def combined(factors: dict) -> float:
    """Product of the multiplier factors a project carried."""
    out = 1.0
    for name, count in factors.items():
        if FACTORS[name]["kind"] == "multiplier":
            out *= multiplier(name, count)
    return out


def project(record: dict, units: float, states: dict[str, int]) -> dict:
    """What one logged project implies for the new one.

    Start from the record's all-in rate (its effort per scope unit, accidents
    included). Move it only for a factor whose state in the new project is known:
    a multiplier by the ratio new/record, an additive item by replacing the record's
    size-scaled share. A factor unknown in the new project changes nothing, so an
    unanswered checklist returns the record as it was. Where the record is silent on
    a factor, a verified risk still counts in full and a verified absence earns no
    credit; `silent_on` names those factors, because the record may already carry
    the cost.
    """
    theirs = record["factors"]
    scale = units / record["scope_units"]
    ratio = 1.0
    add = [0.0, 0.0, 0.0]
    notes, silent = [], []
    for name, count in states.items():
        spec = FACTORS[name]
        if name not in theirs and count:
            silent.append(name)
        if spec["kind"] == "multiplier":
            was = multiplier(name, theirs[name]) if name in theirs else 1.0
            step = multiplier(name, count) / was
            if abs(step - 1) > 1e-9:
                notes.append(f"{name} x{step:.3f}")
            ratio *= step
        else:
            new = additive(name, count)
            was = additive(name, theirs[name])[1] * scale if name in theirs else 0.0
            delta = [n - was for n in new]
            if any(abs(d) > 1e-9 for d in delta):
                notes.append(f"{name} {delta[1]:+.1f}")
            add = [add[i] + delta[i] for i in range(3)]  # low, likely, high; runs on Python 3.9
    plain = record["mandays"] * scale
    return {
        "record_id": record["record_id"],
        "scope_units": record["scope_units"],
        "mandays": record["mandays"],
        "method": record["method"],
        "all_in_rate": round(record["mandays"] / record["scope_units"], 4),
        "adjustments": notes,
        "silent_on": silent,
        "unadjusted": plain,
        "low": max(plain * ratio + add[0], 0.0),
        "likely": max(plain * ratio + add[1], 0.0),
        "high": max(plain * ratio + add[2], 0.0),
    }


def backtest(records: list[dict]) -> list[dict]:
    """Leave-one-out: predict each logged project from the others, using the factor
    states that project recorded. The miss is what this history can and cannot predict."""
    out = []
    for held in records:
        others = [r for r in records if r is not held]
        guesses = [project(r, held["scope_units"], held["factors"])["likely"] for r in others]
        predicted = statistics.median(guesses)
        if predicted > 0:
            out.append(
                {
                    "record_id": held["record_id"],
                    "actual": held["mandays"],
                    "predicted": round(predicted, 1),
                    "miss": round(held["mandays"] / predicted - 1, 2),
                }
            )
    return out


# --- inputs ----------------------------------------------------------------------
def scope_units(counts: dict) -> float:
    return round(sum(w * (counts.get(k) or 0) for k, w in WEIGHTS.items()), 2)


def load_json(path: str, what: str) -> dict:
    try:
        doc = json.loads(Path(path).read_text("utf-8"))
    except (OSError, ValueError) as exc:
        raise InputError(f"cannot read {what} {path} ({exc})") from None
    if not isinstance(doc, dict):
        raise InputError(f"{what} {path} must be a JSON object")
    return doc


def measured_states(m: dict) -> dict[str, tuple[int, str]]:
    """Factor states a measured profile settles: name -> (count, evidence)."""
    out: dict[str, tuple[int, str]] = {}
    if m.get("ci_system_count") is not None:
        n = m["ci_system_count"]
        out["extra_ci_system"] = (max(n - 1, 0), f"ci_system_count = {n}")
    if m.get("platform_target_count"):
        n = m["platform_target_count"]
        out["extra_environment"] = (max(n - 3, 0), f"platform_target_count = {n}")
    if m.get("ui_components_cc_gt_50") is not None:
        out["large_ui_component"] = (m["ui_components_cc_gt_50"], "ui_components_cc_gt_50")
    tests, gate = m.get("test_file_count"), m.get("automated_test_gate")
    if tests == 0 and gate is False:
        out["no_test_gate"] = (1, "no test files and no test command in CI")
    elif tests and gate:
        out["no_test_gate"] = (0, f"{tests} test files and a test command in CI")
    share, routes = m.get("route_module_concentration"), m.get("api_route_count") or 0
    if share is not None and routes >= 20:
        evidence = f"largest route module holds {share:.0%} of {routes} routes"
        out["monolithic_routes"] = (int(share > 0.5), evidence)
    return out


def parse_states(present: list[str], absent: list[str]) -> dict[str, tuple[int, str]]:
    out: dict[str, tuple[int, str]] = {}
    for raw, is_present in [(x, True) for x in present] + [(x, False) for x in absent]:
        head, sep, evidence = raw.partition("=")
        name, _, count = head.partition(":")
        if name not in FACTORS:
            raise InputError(f"unknown factor {name!r}; known: {', '.join(FACTORS)}")
        if not sep or len(evidence.strip()) < 3:
            raise InputError(
                f"{name}: say what shows it, as NAME=EVIDENCE (an artifact, a measurement, who said so)"
            )
        if not is_present:
            if count:
                raise InputError(f"--absent {name} takes no count")
            out[name] = (0, evidence.strip())
            continue
        try:
            n = int(count) if count else 1
        except ValueError:
            raise InputError(f"{name}: the count must be a whole number, got {count!r}") from None
        if n < 1 or (n > 1 and not FACTORS[name]["per_count"]):
            more = " or more" if FACTORS[name]["per_count"] else ""
            raise InputError(f"{name}: a present factor has count 1{more}")
        out[name] = (n, evidence.strip())
    return out


def read_records(folder: Path | None) -> tuple[list[dict], list[dict], list[dict]]:
    """(delivered timesheet records, other records with effort, skipped with the reason)."""
    eligible, anchors, skipped = [], [], []
    for path in sorted(folder.glob("*.json")) if folder and folder.is_dir() else []:
        try:
            doc = json.loads(path.read_text("utf-8"))
        except (OSError, ValueError):
            doc = None
        if not isinstance(doc, dict):
            skipped.append({"record_id": path.stem, "why": "not readable JSON"})
            continue
        rid = doc.get("record_id", path.stem)
        effort = doc.get("effort") or {}
        total = effort.get("total_mandays") or {}
        units = (doc.get("scores") or {}).get("scope_units")
        if units is None:
            units = ((doc.get("metrics") or {}).get("scope_units") or {}).get("value")
        why = None
        if doc.get("contract_version") != CONTRACT["contract_version"]:
            why = f"made under contract {doc.get('contract_version')!r}"
        elif doc.get("parent_id"):
            why = f"a sub-phase of {doc['parent_id']}, not a project of its own"
        elif not isinstance(units, (int, float)) or units <= 0:
            why = "no scope_units"
        elif not isinstance(total.get("p50"), (int, float)) or total["p50"] <= 0:
            why = "no effort total"
        if why:
            skipped.append({"record_id": rid, "why": why})
            continue
        factors = doc.get("factors") or {}
        record = {
            "record_id": rid,
            "scope_units": float(units),
            "mandays": float(total["p50"]),
            "method": effort.get("method"),
            "status": doc.get("status"),
            "factors": {k: v for k, v in factors.items() if k in FACTORS and isinstance(v, int)},
        }
        actuals = effort.get("method") in CONTRACT["record"]["calibration_methods"]
        (eligible if actuals and doc.get("status") == "delivered" else anchors).append(record)
    return eligible, anchors, skipped


# --- the range -------------------------------------------------------------------
def bounds(projections: list[dict], likely: float, pad: float) -> tuple[float, float]:
    low = min(p["low"] for p in projections) * (1 - pad)
    high = max(p["high"] for p in projections) * (1 + pad)
    return round(min(low, likely), 1), round(max(high, likely), 1)


def estimate(
    units, states, measured, records, use=(), use_reason="", items=(), fte=None, phases=False
):
    eligible, anchors, skipped = records
    if eligible:
        tier, pool = "logged", eligible
        note = f"{len(eligible)} delivered project(s) with timesheet actuals"
    else:
        tier = "anchor"
        builtin = {**ANCHOR, "record_id": ANCHOR["record_id"] + " (built in)"}
        pool = anchors or [builtin]
        note = (
            "no delivered project with timesheet actuals: the figures rest on reconstructed "
            "effort and are illustrative"
        )
    chosen = pool
    if use:
        chosen = [r for r in pool if r["record_id"] in use]
        missing = sorted(set(use) - {r["record_id"] for r in chosen})
        if missing:
            raise InputError(
                f"--use names records that are not in the {tier} class: {', '.join(missing)}"
            )
    counts = {name: count for name, (count, _e) in states.items()}
    projections = [project(r, units, counts) for r in pool]
    by_id = {p["record_id"]: p for p in projections}
    picked = [by_id[r["record_id"]] for r in chosen]
    likely = statistics.median(p["likely"] for p in picked)

    tested = backtest(eligible) if len(eligible) >= TIERS["backtest_min_records"] else []
    worst = max((abs(t["miss"]) for t in tested), default=0.0)
    sizes = [r["scope_units"] for r in chosen]
    band = TIERS["size_band"]
    extrapolated = units < band[0] * min(sizes) or units > band[1] * max(sizes)
    pad = max(TIERS["pad"], worst) + (TIERS["pad_extrapolated_add"] if extrapolated else 0)
    low, high = bounds(picked, likely, pad)

    warnings = []
    if extrapolated:
        warnings.append(
            f"{units:g} scope units is outside the size band of the class "
            f"({min(sizes):g} to {max(sizes):g}): linear scaling is unverified here, so the "
            "range is wider"
        )
    if worst > TIERS["pad"]:
        warnings.append(
            f"the backtest missed by up to {worst:.0%}, so the range is padded by that "
            f"instead of {TIERS['pad']:.0%}"
        )
    ours = combined({n: c for n, c in counts.items() if FACTORS[n]["kind"] == "multiplier"})
    theirs = max(combined(r["factors"]) for r in pool)
    if ours > theirs + 1e-9:
        warnings.append(
            f"verified factors multiply to x{ours:.2f}, more than any class project carried "
            f"(x{theirs:.2f}): factor values are unvalidated priors and compound, so read the "
            "outside view beside the likely value"
        )
    silent = sorted({name for p in picked for name in p["silent_on"]})
    if silent:
        warnings.append(
            "class records say nothing about "
            + ", ".join(silent)
            + ": the effect was applied in full and may already be inside their effort"
        )

    factors = []
    for name, spec in FACTORS.items():
        row = {"name": name, "kind": spec["kind"], "state": "unknown", "count": None}
        row.update(evidence=None, source=None)
        if name in states:
            count, evidence = states[name]
            row.update(
                state="present" if count else "absent",
                count=count,
                evidence=evidence,
                source="measured" if name in measured else "stated",
            )
        factors.append(row)

    def rounded(p: dict) -> dict:
        keys = ("unadjusted", "low", "likely", "high")
        return {**p, **{k: round(p[k], 1) for k in keys}, "used": p in picked}

    result = {
        "schema_version": 1,
        "contract_version": CONTRACT["contract_version"],
        "scope_units": units,
        "tier": tier,
        "tier_note": note,
        "range": {
            "low": low,
            "likely": round(likely, 1),
            "high": high,
            "pad": round(pad, 2),
            "extrapolated": extrapolated,
        },
        "outside_view": round(statistics.median(p["unadjusted"] for p in picked), 1),
        "class": [rounded(p) for p in projections],
        "agreed_class": {"records": sorted(use), "reason": use_reason} if use else None,
        "range_all_records": None,
        "backtest": tested,
        "excluded_records": list(skipped),
        "factors": factors,
        "open_questions": [FACTORS[f["name"]]["ask"] for f in factors if f["state"] == "unknown"],
        "warnings": warnings,
        "phases": None,
        "rework_reserve": None,
        "line_items": None,
        "duration_weeks": None,
    }
    if tier == "logged":
        why = "not a delivered project with timesheet actuals"
        result["excluded_records"] += [{"record_id": r["record_id"], "why": why} for r in anchors]
    if use and len(chosen) < len(pool):
        every = statistics.median(p["likely"] for p in projections)
        lo, hi = bounds(projections, every, pad)
        result["range_all_records"] = {"low": lo, "likely": round(every, 1), "high": hi}
    if phases:
        if likely < TIERS["phase_split_min_mandays"]:
            warnings.append(
                "no phase split: the total is too small for one project's phase mix to mean anything"
            )
        else:
            parts = CONTRACT["phase_parts"]
            whole = sum(parts.values())
            result["phases"] = {
                name: round(likely * part / whole, 1) for name, part in parts.items()
            }
    if counts.get("no_test_gate"):
        lo, hi = TIERS["rework_reserve_without_test_gate"]
        result["rework_reserve"] = {
            "low": round(likely * lo, 1),
            "high": round(likely * hi, 1),
            "basis": f"{lo:.0%} to {hi:.0%} of the likely value, held for post-UAT rework because "
            "there is no automated test gate; it is inside the total, not on top",
        }
    if items:
        lo = sum(count * CONTRACT["unit_sizes"][size][0] for _l, count, size in items)
        hi = sum(count * CONTRACT["unit_sizes"][size][1] for _l, count, size in items)
        if lo <= high and hi >= low:
            verdict = "overlaps the range"
        else:
            verdict = "below the range" if hi < low else "above the range"
        result["line_items"] = {
            "low": round(lo, 1),
            "high": round(hi, 1),
            "verdict": verdict,
            "items": [{"label": label, "count": c, "size": s} for label, c, s in items],
        }
    if fte:
        weeks = {k: round(result["range"][k] / (fte * 5), 1) for k in ("low", "likely", "high")}
        result["duration_weeks"] = {**weeks, "fte": fte}
    return result


def report(r: dict) -> str:
    rng = r["range"]
    out = [
        f"# Effort estimate: {md(rng['low'])} to {md(rng['high'])} mandays, likely {md(rng['likely'])}",
        f"tier: {r['tier']} ({r['tier_note']})",
        f"scope units: {r['scope_units']:g}; range pad +-{rng['pad']:.0%}"
        + ("; extrapolated beyond the class sizes" if rng["extrapolated"] else ""),
        f"outside view (class median, no factor moved): {md(r['outside_view'])} mandays",
        "This is a planning range, not a confidence interval, and not a quote.",
    ]
    if r["agreed_class"]:
        agreed = r["agreed_class"]
        out.append(f"class agreed: {', '.join(agreed['records'])} ({agreed['reason']})")
    if r["range_all_records"]:
        a = r["range_all_records"]
        out.append(
            f"with every record instead: {md(a['low'])} to {md(a['high'])} mandays, "
            f"likely {md(a['likely'])}"
        )
    out += [
        "",
        "| Class record | Scope units | Mandays | Method | Mandays per unit | Implies here | Adjusted for |",
        "|---|---|---|---|---|---|---|",
    ]
    for c in r["class"]:
        mark = "" if c["used"] else " (not in the agreed class)"
        out.append(
            f"| {c['record_id']}{mark} | {c['scope_units']:g} | {md(c['mandays'])} | {c['method']} "
            f"| {c['all_in_rate']:g} | {md(c['likely'])} | {', '.join(c['adjustments']) or 'nothing'} |"
        )
    if r["backtest"]:
        out += ["", "Backtest (each logged project predicted from the others):"]
        out += [
            f"- {t['record_id']}: actual {md(t['actual'])}, predicted {md(t['predicted'])}, "
            f"miss {t['miss']:+.0%}"
            for t in r["backtest"]
        ]
    out += ["", "| Factor | State | Count | Evidence |", "|---|---|---|---|"]
    for f in r["factors"]:
        count = "-" if f["count"] is None else f["count"]
        evidence = f["evidence"] or "not asked or not known"
        out.append(f"| {f['name']} | {f['state']} | {count} | {evidence} |")
    if r["open_questions"]:
        out += ["", "Open questions (each unknown factor is assumed to be as it was in the class):"]
        out += [f"- {q}" for q in r["open_questions"]]
    if r["phases"]:
        out += [
            "",
            "Phase split of the likely value (the mix of one reference project, not a plan):",
        ]
        out.append(", ".join(f"{k} {md(v)}" for k, v in r["phases"].items()))
    if r["rework_reserve"]:
        rr = r["rework_reserve"]
        out += ["", f"Rework reserve: {md(rr['low'])} to {md(rr['high'])} mandays ({rr['basis']})."]
    if r["line_items"]:
        li = r["line_items"]
        out += [
            "",
            f"Line-item cross-check: {md(li['low'])} to {md(li['high'])} mandays, {li['verdict']}.",
        ]
    if r["duration_weeks"]:
        d = r["duration_weeks"]
        out += [
            "",
            f"At {d['fte']:g} FTE: {md(d['low'])} to {md(d['high'])} weeks, likely {md(d['likely'])}.",
        ]
    if r["excluded_records"]:
        out += ["", "Records not used:"]
        out += [f"- {x['record_id']}: {x['why']}" for x in r["excluded_records"]]
    if r["warnings"]:
        out += ["", "Warnings:"] + [f"- {w}" for w in r["warnings"]]
    return "\n".join(out)


def cmd_range(args) -> int:
    measured: dict[str, tuple[int, str]] = {}
    stamp = {"scope_source": None, "scope_reviewed": None}
    if args.profile:
        doc = load_json(args.profile, "profile")
        if (doc.get("tool") or {}).get("contract_version") != CONTRACT["contract_version"]:
            raise InputError("the profile was made under another contract version; measure again")
        metrics = doc.get("metrics") or {}
        units = (doc.get("scores") or {}).get("scope_units", metrics.get("scope_units"))
        reviewed = bool((doc.get("review") or {}).get("scope_reviewed"))
        if not reviewed and not args.allow_unreviewed:
            raise InputError(
                "the profile's scope counts were never confirmed by a person. Have them confirmed "
                "(measure again with --reviewed). Pass --allow-unreviewed only if the user said to "
                "go ahead without that; the estimate is then stamped as built on unreviewed scope"
            )
        measured = measured_states(metrics)
        stamp.update(scope_source="measured profile", scope_reviewed=reviewed)
    elif args.counts:
        doc = load_json(args.counts, "counts file")
        counts = doc.get("metrics", doc)
        flat = {k: (v.get("value") if isinstance(v, dict) else v) for k, v in counts.items()}
        missing = [
            k
            for k in WEIGHTS
            if not isinstance(flat.get(k), (int, float)) or isinstance(flat.get(k), bool)
        ]
        if missing:
            raise InputError(
                "every scope count must be stated, with 0 where there is none. An unstated "
                "count is not zero. Missing: " + ", ".join(missing)
            )
        units = scope_units(flat)
        stamp.update(scope_source="stated counts")
    else:
        units = args.scope_units
        stamp.update(scope_source="stated scope units")
    if not isinstance(units, (int, float)) or units <= 0:
        raise InputError("scope units must be a number above zero")
    explicit = parse_states(args.present, args.absent)
    states = {**measured, **explicit}
    items = []
    for raw in args.item:
        parts = raw.split(":")
        if len(parts) != 3 or parts[2] not in CONTRACT["unit_sizes"] or not parts[1].isdigit():
            sizes = ", ".join(CONTRACT["unit_sizes"])
            raise InputError(f"--item takes LABEL:COUNT:SIZE with SIZE one of {sizes}, got {raw!r}")
        items.append((parts[0], int(parts[1]), parts[2]))
    use = [x.strip() for x in args.use.split(",") if x.strip()] if args.use else []
    reason = (args.use_reason or "").strip()
    if use and len(reason) < 3:
        raise InputError("--use needs --use-reason: who agreed to this reference class, and why")
    result = estimate(
        float(units),
        states,
        set(measured) - set(explicit),
        read_records(Path(args.records)),
        use,
        reason,
        items,
        args.fte,
        args.phases,
    )
    result["stamp"] = stamp
    if stamp["scope_reviewed"] is False:
        result["warnings"].append("built on scope counts no person has confirmed")
    if args.out != "-":
        target = Path(args.out)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    print(report(result))
    if args.out != "-":
        print(f"\nwrote {args.out}")
    return 0


def check_plan(est: dict, stated: float) -> dict:
    rng = est["range"]
    if stated < rng["low"]:
        verdict = "below the range"
    elif stated > rng["high"]:
        verdict = "above the range"
    elif stated < rng["likely"]:
        verdict = "inside the range, below the likely value"
    else:
        verdict = "inside the range, at or above the likely value"
    return {
        "stated_mandays": round(stated, 1),
        "range": rng,
        "verdict": verdict,
        "share_of_likely": round(stated / rng["likely"], 2),
        "gap_to_likely": round(rng["likely"] - stated, 1),
    }


def cmd_check(args) -> int:
    est = load_json(args.estimate, "estimate")
    if "range" not in est:
        raise InputError(f"{args.estimate} holds no range; run `range` first")
    if args.mandays is not None:
        stated, how = args.mandays, f"{args.mandays:g} mandays"
    elif args.weeks is not None and args.fte:
        stated = args.weeks * args.fte * 5
        how = f"{args.weeks:g} weeks x {args.fte:g} FTE x 5 days = {stated:g} mandays"
    else:
        raise InputError("give the plan as --mandays N, or as --weeks N with --fte N")
    c = check_plan(est, stated)
    rng = c["range"]
    gap = c["gap_to_likely"]
    where = f"{md(gap)} mandays short of it" if gap > 0 else f"{md(-gap)} mandays above it"
    print(f"Stated plan: {how}.")
    print(
        f"Estimate (tier {est['tier']}): {md(rng['low'])} to {md(rng['high'])} mandays, "
        f"likely {md(rng['likely'])}."
    )
    print(f"The plan is {c['verdict']}: {c['share_of_likely']:.0%} of the likely value, {where}.")
    print(
        "This compares effort with capacity only. A calendar blocker, such as waiting on "
        "another team, is not in it."
    )
    if est["tier"] == "anchor":
        print(
            f"Context: the one reference project behind this tier ran {ANCHOR['plan_slip']:g}x "
            "its planned duration."
        )
    print(json.dumps(c))
    return 0


def self_test() -> int:
    none: tuple = ([], [], [])
    # An unanswered checklist, and a verified clone, both return the reference as it was.
    blank = estimate(314.75, {}, set(), none, phases=True)
    assert blank["tier"] == "anchor" and blank["outside_view"] == 130.0
    expected = {"low": 78.0, "likely": 130.0, "high": 182.0, "pad": 0.4, "extrapolated": False}
    assert blank["range"] == expected, blank["range"]
    assert sum(blank["phases"].values()) == 130.0 and blank["rework_reserve"] is None
    clone = estimate(314.75, {k: (v, "same") for k, v in ANCHOR["factors"].items()}, set(), none)
    assert clone["range"]["likely"] == 130.0 and not clone["warnings"], clone
    assert clone["phases"] is None and clone["rework_reserve"]["low"] == 19.5
    # A small tool with tests and one environment: credit for two verified absences, wider pad.
    absent = {"no_test_gate": (0, "ci runs tests"), "extra_environment": (0, "one env")}
    small = estimate(40, absent, set(), none, phases=True)
    expected = {"low": 5.0, "likely": 12.4, "high": 19.9, "pad": 0.6, "extrapolated": True}
    assert small["range"] == expected, small["range"]
    assert small["phases"] is None and len(small["warnings"]) == 2, small["warnings"]
    # Per-record projection: an unknown factor moves no record (the invariant a product of
    # per-factor medians breaks), and silence in a record earns no credit.
    recs = [
        {"record_id": "p1", "scope_units": 100.0, "mandays": 60.0, "factors": {"data_dependency": 1, "no_test_gate": 1}},
        {"record_id": "p2", "scope_units": 100.0, "mandays": 80.0, "factors": {"data_dependency": 1}},
        {"record_id": "p3", "scope_units": 200.0, "mandays": 200.0, "factors": {}},
    ]  # fmt: skip
    recs = [{**r, "method": "timesheet", "status": "delivered"} for r in recs]
    old = {**ANCHOR, "record_id": "a"}
    plain = estimate(100, {}, set(), (recs, [old], []))
    assert plain["tier"] == "logged" and [c["likely"] for c in plain["class"]] == [
        60.0,
        80.0,
        100.0,
    ]
    # backtest: each record predicted from the other two under its own recorded factors;
    # the worst miss replaces the default pad when it is larger
    misses = {t["record_id"]: t["miss"] for t in plain["backtest"]}
    assert misses == {"p1": -0.46, "p2": -0.09, "p3": 0.43}, misses
    expected = {"low": 32.4, "likely": 80.0, "high": 146.0, "pad": 0.46, "extrapolated": False}
    assert plain["range"] == expected, plain["range"]
    why = "not a delivered project with timesheet actuals"
    assert plain["excluded_records"] == [{"record_id": "a", "why": why}]
    states = {"no_test_gate": (0, "gate"), "platform_change": (1, "planned")}
    moved = estimate(100, states, set(), (recs, [], []), ["p1", "p2"], "user: same team", fte=4)
    got = {c["record_id"]: c["likely"] for c in moved["class"]}
    assert got == {"p1": round(60 / 1.15 + 6.5, 1), "p2": 86.5, "p3": 106.5}, got
    assert moved["range"]["likely"] == round((60 / 1.15 + 6.5 + 86.5) / 2, 1)
    assert moved["range"]["high"] == round((80 + 8) * 1.46, 1), moved["range"]
    assert moved["range_all_records"]["high"] == round((100 + 8) * 1.46, 1)
    assert moved["duration_weeks"]["likely"] == 3.6 and "platform_change" in moved["warnings"][-1]
    check = check_plan(plain, 40)
    assert check["verdict"] == "inside the range, below the likely value"
    assert check["share_of_likely"] == 0.5 and check_plan(plain, 30)["verdict"] == "below the range"
    assert multiplier("data_dependency", 5) == 1.5 and multiplier("no_test_gate", 0) == 1.0
    assert scope_units({"datastore_count": 1, "config_key_count": 3}) == 4.75
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        good = {
            "record_id": "proj-0001", "contract_version": CONTRACT["contract_version"],
            "status": "delivered", "scores": {"scope_units": 50},
            "effort": {"method": "timesheet", "total_mandays": {"p50": 30}},
            "factors": {"no_test_gate": 1, "bogus": 2},
        }  # fmt: skip
        guess = {"method": "estimated", "total_mandays": {"p50": 44}}
        variants = {
            "proj-0001": good,
            "proj-0001-db": {**good, "record_id": "proj-0001-db", "parent_id": "proj-0001"},
            "proj-0002": {**good, "record_id": "proj-0002", "contract_version": "0"},
            "proj-0003": {**good, "record_id": "proj-0003", "effort": guess},
            "proj-0004": {**good, "record_id": "proj-0004", "status": "in_flight"},
        }
        for name, doc in variants.items():
            (folder / f"{name}.json").write_text(json.dumps(doc))
        eligible, anchors, skipped = read_records(folder)
        assert [r["record_id"] for r in eligible] == ["proj-0001"]
        assert eligible[0]["factors"] == {"no_test_gate": 1}
        assert [r["record_id"] for r in anchors] == ["proj-0003", "proj-0004"] and len(skipped) == 2
    for bad in (["nope=x"], ["no_test_gate"], ["no_test_gate:2=twice"]):
        try:
            parse_states(bad, [])
        except InputError:
            continue
        raise AssertionError(f"accepted {bad}")
    print("self-test ok")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Manday planning range from scope units and records.")
    ap.add_argument("--self-test", action="store_true")
    sub = ap.add_subparsers(dest="command")
    rng = sub.add_parser("range", help="compute the range")
    src = rng.add_mutually_exclusive_group(required=True)
    src.add_argument("--profile", help="estimation/metrics.json from the analyzer")
    src.add_argument("--counts", help="flat JSON with every scope count, for planned work")
    src.add_argument("--scope-units", type=float, help="scope units, when already known")
    rng.add_argument("--records", default="estimation/records", help="folder of project records")
    rng.add_argument("--use", help="comma-separated record ids of an agreed reference class")
    rng.add_argument("--use-reason", help="who agreed to that class, and why")
    rng.add_argument("--present", action="append", default=[], metavar="NAME[:COUNT]=EVIDENCE")
    rng.add_argument("--absent", action="append", default=[], metavar="NAME=EVIDENCE")
    rng.add_argument("--item", action="append", default=[], metavar="LABEL:COUNT:SIZE")
    rng.add_argument("--fte", type=float, help="team size, to express the range in weeks")
    rng.add_argument("--phases", action="store_true", help="add one reference project's phase mix")
    rng.add_argument("--allow-unreviewed", action="store_true", help="accept unconfirmed scope")
    rng.add_argument("--out", default="estimation/estimate.json", help="where to write, or -")
    chk = sub.add_parser("check", help="compare a stated plan with a written estimate")
    chk.add_argument("--estimate", default="estimation/estimate.json")
    chk.add_argument("--mandays", type=float)
    chk.add_argument("--weeks", type=float)
    chk.add_argument("--fte", type=float)
    args = ap.parse_args()
    if args.self_test:
        return self_test()
    handlers = {"range": cmd_range, "check": cmd_check}
    if args.command not in handlers:
        ap.print_usage(sys.stderr)
        return 2
    try:
        return handlers[args.command](args)
    except InputError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
