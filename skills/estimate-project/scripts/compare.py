#!/usr/bin/env python3
"""Rank logged project records by similarity to a metrics profile.

Part of the estimate-project skill. Standard library only; reads local JSON, writes
one JSON file. It reports how alike projects are and what happened on the nearest
ones. It never outputs effort, a rate or a schedule: turning a reference class into
mandays is the estimate's job.

Usage:
    compare.py --profile FILE [--records estimation/records] [--drop ID=REASON ...]
               [--top 5] [--out estimation/comparison.json]
    compare.py --self-test

Exit codes: 0 ok, 1 self-test failure, 2 usage error or unreadable input.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

try:
    CONTRACT = json.loads(
        (Path(__file__).resolve().parent.parent / "assets" / "contract.json").read_text("utf-8")
    )
except (OSError, ValueError) as exc:
    sys.exit(f"error: assets/contract.json next to scripts/ is missing or unreadable ({exc})")
GROUPS = {g: keys for g, keys in CONTRACT["metric_groups"].items() if g != "bookkeeping"}
RULES = CONTRACT["comparison"]


def flat_metrics(doc: dict) -> dict[str, float]:
    """Numeric metrics of a profile, a record, or a flat {key: value} file."""
    raw = doc.get("metrics", doc) if isinstance(doc, dict) else {}
    out: dict[str, float] = {}
    for key, value in raw.items() if isinstance(raw, dict) else ():
        if isinstance(value, dict):
            value = value.get("value")
        if isinstance(value, (bool, int, float)):
            out[key] = float(value)  # a boolean compares as 0 or 1
    return out


def contract_of(doc: dict) -> str | None:
    if not isinstance(doc, dict):
        return None
    return doc.get("contract_version") or (doc.get("tool") or {}).get("contract_version")


def distance(a: float, b: float) -> float:
    """Symmetric relative difference in [0, 1]: 0 equal, 0.5 one is half the other."""
    top = max(abs(a), abs(b))
    return abs(a - b) / top if top else 0.0


def compare(profile: dict[str, float], record: dict[str, float]) -> dict:
    """Similarity over shared contract keys, averaged per metric group.

    Averaging per group keeps a dozen correlated size metrics from outvoting scope.
    A key where both sides are zero says nothing and is skipped.
    """
    per_key: dict[str, float] = {}
    per_group: dict[str, float] = {}
    for group, keys in GROUPS.items():
        ds = []
        for key in keys:
            if key in profile and key in record and (profile[key] or record[key]):
                per_key[key] = distance(profile[key], record[key])
                ds.append(per_key[key])
        if ds:
            per_group[group] = sum(ds) / len(ds)
    if len(per_key) < RULES["min_shared"]:
        return {"shared_metrics": len(per_key), "similarity": None}
    similarity = 1 - sum(per_group.values()) / len(per_group)
    order = sorted(per_key, key=lambda k: (per_key[k], k))

    def show(key: str) -> dict:
        return {"metric": key, "this": profile[key], "record": record[key]}

    return {
        "shared_metrics": len(per_key),
        "similarity": round(similarity, 2),
        "groups": {g: round(1 - d, 2) for g, d in per_group.items()},
        "closest": [show(k) for k in order[:3]],
        "most_different": [show(k) for k in reversed(order[-3:]) if per_key[k] > 0],
    }


def class_block(entry: dict) -> str:
    """Why a ranked record is not in the reference class, or "" when it is."""
    if entry["similarity"] < RULES["class_min_similarity"]:
        return f"similarity {entry['similarity']:.2f} is under {RULES['class_min_similarity']}"
    if entry["shared_metrics"] < RULES["class_min_shared"]:
        return f"only {entry['shared_metrics']} shared metrics (a class member needs {RULES['class_min_shared']})"
    scope = entry["groups"].get("scope")
    if scope is None:
        return "no scope counts in common"
    if scope < RULES["class_min_scope_similarity"]:
        return f"scope similarity {scope:.2f} is under {RULES['class_min_scope_similarity']}"
    return ""


def summarize(doc: dict) -> dict:
    """What a neighbour teaches, without any effort figure."""
    effort = doc.get("effort") or {}
    drivers = doc.get("drivers") or {}
    blew = [d.get("driver") for d in drivers.get("blew_up") or [] if isinstance(d, dict)]
    actuals = effort.get("method") in CONTRACT["record"]["calibration_methods"]
    return {
        "archetype": doc.get("archetype"),
        "status": doc.get("status"),
        "effort_method": effort.get("method"),
        "has_timesheet_actuals": actuals,
        "can_calibrate": actuals and doc.get("status") == "delivered",
        "what_blew_up": [d for d in blew if d][:4],
        "what_was_cheap": [c for c in drivers.get("cheap") or [] if isinstance(c, str)][:3],
        "deferrals": doc.get("deferrals") or {},
        "factors": doc.get("factors") or {},
    }


def run(
    profile_doc: dict, records: dict[str, dict], top: int, drops: dict[str, str] | None = None
) -> dict:
    profile = flat_metrics(profile_doc)
    mine = contract_of(profile_doc) or CONTRACT["contract_version"]
    drops = drops or {}
    ranked, components, unusable = [], [], []
    for name in sorted(records):
        doc = records[name]
        rid = doc.get("record_id", name) if isinstance(doc, dict) else name
        theirs = contract_of(doc)
        if theirs != mine:
            unusable.append(
                {"record_id": rid, "why": f"made under contract {theirs!r}, profile is {mine!r}"}
            )
            continue
        result = compare(profile, flat_metrics(doc))
        if result["similarity"] is None:
            unusable.append(
                {
                    "record_id": rid,
                    "why": f"only {result['shared_metrics']} shared metrics (minimum {RULES['min_shared']})",
                }
            )
            continue
        entry = {"record_id": rid, **result, **summarize(doc)}
        if doc.get("parent_id"):
            entry["parent_id"] = doc["parent_id"]
            components.append(entry)
            continue
        entry["not_in_class"] = f"dropped: {drops[rid]}" if rid in drops else class_block(entry)
        ranked.append(entry)
    unknown = sorted(set(drops) - {e["record_id"] for e in ranked})
    if unknown:
        raise ValueError(f"--drop names records that were not ranked: {', '.join(unknown)}")
    ranked.sort(key=lambda e: (-e["similarity"], e["record_id"]))
    components.sort(key=lambda e: (-e["similarity"], e["record_id"]))
    members = [e for e in ranked if not e["not_in_class"]]
    return {
        "schema_version": 1,
        "contract_version": mine,
        "profile_metrics": len(profile),
        "ranked": ranked[:top],
        "ranked_total": len(ranked),
        "components": components[:top],
        "not_comparable": unusable,
        "dropped": [{"record_id": k, "why": v} for k, v in sorted(drops.items())],
        "reference_class": [e["record_id"] for e in members],
        "calibration_candidates": [e["record_id"] for e in members if e["can_calibrate"]],
        "rule": (
            "similarity = 1 - mean per-group relative difference. A class member needs "
            f"similarity >= {RULES['class_min_similarity']}, at least {RULES['class_min_shared']} shared "
            f"metrics and scope similarity >= {RULES['class_min_scope_similarity']}."
        ),
    }


def report(result: dict) -> str:
    out = ["# Project comparison", ""]
    if not result["ranked"]:
        out.append("No comparable record. Nothing here can serve as a reference class.")
    else:
        out += [
            "| Rank | Record | Similarity | Shared metrics | In class | Timesheet actuals | Archetype |",
            "|---|---|---|---|---|---|---|",
        ]
        for i, e in enumerate(result["ranked"], 1):
            actuals = (
                "yes" if e["has_timesheet_actuals"] else f"no ({e['effort_method'] or 'none'})"
            )
            member = "yes" if not e["not_in_class"] else f"no: {e['not_in_class']}"
            out.append(
                f"| {i} | {e['record_id']} | {e['similarity']:.2f} | {e['shared_metrics']} | {member} "
                f"| {actuals} | {e['archetype'] or '-'} |"
            )
        if result["ranked_total"] > len(result["ranked"]):
            out.append(
                f"({result['ranked_total']} records ranked; the table shows the first {len(result['ranked'])})"
            )
        if result["reference_class"]:
            out += ["", "Reference class: " + ", ".join(result["reference_class"])]
            can = result["calibration_candidates"]
            out.append(
                "Of these, delivered with timesheet actuals (usable to calibrate an estimate): "
                + (", ".join(can) if can else "none")
            )
        else:
            best = result["ranked"][0]
            out += [
                "",
                f"No reference class: the closest record is {best['record_id']} at {best['similarity']:.2f} "
                f"({best['not_in_class']}). Anything built on these records is extrapolation.",
            ]
        for e in result["ranked"][:3]:
            out += ["", f"## {e['record_id']} ({e['similarity']:.2f})"]
            out.append("by group: " + ", ".join(f"{g} {s:.2f}" for g, s in e["groups"].items()))
            out.append(
                "closest: "
                + "; ".join(f"{d['metric']} {d['this']:g} vs {d['record']:g}" for d in e["closest"])
            )
            out.append(
                "most different: "
                + "; ".join(
                    f"{d['metric']} {d['this']:g} vs {d['record']:g}" for d in e["most_different"]
                )
            )
            if e["what_blew_up"]:
                out.append("what went wrong there: " + "; ".join(e["what_blew_up"]))
            if e["what_was_cheap"]:
                out.append("what was cheap there: " + "; ".join(e["what_was_cheap"]))
            if e["deferrals"]:
                out.append(
                    "deferred there: " + ", ".join(f"{k} {v}" for k, v in e["deferrals"].items())
                )
    if result["components"]:
        out += ["", "Sub-phase records (detail for their parent, never a project of their own):"]
        out += [
            f"- {e['record_id']} (part of {e['parent_id']}): {e['similarity']:.2f}"
            for e in result["components"]
        ]
    if result["not_comparable"]:
        out += ["", "Not comparable:"] + [
            f"- {u['record_id']}: {u['why']}" for u in result["not_comparable"]
        ]
    out += ["", result["rule"]]
    return "\n".join(out)


def self_test() -> int:
    v = CONTRACT["contract_version"]

    def rec(rid: str, metrics: dict, **extra) -> dict:
        return {
            "record_id": rid,
            "contract_version": v,
            "status": "delivered",
            "metrics": {k: {"value": x} for k, x in metrics.items()},
            **extra,
        }

    base = {
        "production_sloc": 1000, "source_file_count": 40, "test_sloc": 200, "language_count": 2,
        "function_count": 90, "avg_cyclomatic": 3.0, "api_route_count": 20, "ui_screen_or_page_count": 10,
        "db_table_or_collection_count": 8, "datastore_count": 1, "scheduled_job_count": 0,
    }  # fmt: skip
    half = {**base, "api_route_count": 10, "ui_screen_or_page_count": 5}
    size_only = {
        k: base[k]
        for k in (
            "production_sloc",
            "source_file_count",
            "test_sloc",
            "language_count",
            "function_count",
            "avg_cyclomatic",
        )
    }
    other_scope = {
        **base,
        "api_route_count": 1,
        "ui_screen_or_page_count": 1,
        "db_table_or_collection_count": 1,
        "datastore_count": 6,
    }
    timesheet = {"method": "timesheet", "total_mandays": {"p50": 50}}
    records = {
        "a": rec(
            "proj-0001",
            dict(base),
            drivers={"blew_up": [{"driver": "late feed"}], "cheap": ["flags"]},
        ),
        "b": rec("proj-0002", half, effort=timesheet),
        "c": rec("proj-0003-db", dict(base), parent_id="proj-0003"),
        "d": rec("proj-0004", {"production_sloc": 1000, "api_route_count": 20}),
        "e": {**rec("proj-0005", dict(base)), "contract_version": "0"},
        "f": rec("proj-0006", size_only, effort=timesheet),
        "g": rec("proj-0007", other_scope, effort=timesheet),
        "h": rec("proj-0008", half, effort=timesheet, status="in_flight"),
    }
    got = run(
        {"tool": {"contract_version": v}, "metrics": base},
        records,
        9,
        {"proj-0008": "another team"},
    )
    ids = [e["record_id"] for e in got["ranked"]]
    assert ids == ["proj-0001", "proj-0006", "proj-0002", "proj-0008", "proj-0007"], ids
    assert got["ranked"][0]["similarity"] == 1.0 and got["ranked"][0]["shared_metrics"] == 10
    # control flow and size equal (1.0 each); scope: two of four informative keys halved
    assert got["ranked"][2]["similarity"] == round(1 - (0.25 / 3), 2), got["ranked"][2]
    assert got["reference_class"] == ["proj-0001", "proj-0002"], got["reference_class"]
    assert got["calibration_candidates"] == ["proj-0002"]
    why = {e["record_id"]: e["not_in_class"] for e in got["ranked"]}
    assert "shared metrics" in why["proj-0006"] and "scope similarity" in why["proj-0007"], why
    assert why["proj-0008"] == "dropped: another team"
    assert [e["record_id"] for e in got["components"]] == ["proj-0003-db"]
    assert {u["record_id"] for u in got["not_comparable"]} == {"proj-0004", "proj-0005"}
    text = json.dumps(got) + report(got)
    assert "mandays" not in text and '"p50"' not in text, "comparison output must carry no effort"
    assert distance(0, 0) == 0 and distance(5, 10) == 0.5 and distance(0, 3) == 1
    try:
        run({"metrics": base}, records, 5, {"proj-9999": "typo"})
    except ValueError:
        pass
    else:
        raise AssertionError("an unknown --drop id was accepted")
    print("self-test ok")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Rank project records by similarity to a profile.")
    ap.add_argument("--profile", help="metrics profile, record, or flat {metric: value} JSON")
    ap.add_argument("--records", default="estimation/records", help="folder of record JSON files")
    ap.add_argument(
        "--drop",
        action="append",
        default=[],
        metavar="ID=REASON",
        help="keep a record out of the class",
    )
    ap.add_argument("--top", type=int, default=5, help="how many records to print per list")
    ap.add_argument(
        "--out", default="estimation/comparison.json", help="where to write, or - to skip"
    )
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()
    if args.self_test:
        return self_test()
    if not args.profile:
        print("error: --profile is required", file=sys.stderr)
        return 2
    try:
        profile = json.loads(Path(args.profile).read_text("utf-8"))
    except (OSError, ValueError) as exc:
        print(f"error: cannot read the profile ({exc})", file=sys.stderr)
        return 2
    folder = Path(args.records)
    if not folder.is_dir():
        print(f"error: no records folder at {folder}", file=sys.stderr)
        return 2
    drops = {}
    for raw in args.drop:
        rid, sep, reason = raw.partition("=")
        if not sep or len(reason.strip()) < 3:
            print("error: --drop takes ID=REASON, and the reason is who said what", file=sys.stderr)
            return 2
        drops[rid.strip()] = reason.strip()
    records: dict[str, dict] = {}
    for path in sorted(folder.glob("*.json")):
        try:
            doc = json.loads(path.read_text("utf-8"))
        except (OSError, ValueError):
            doc = None
        records[path.stem] = (
            doc
            if isinstance(doc, dict)
            else {"record_id": path.stem, "contract_version": "unreadable"}
        )
    if not flat_metrics(profile):
        print("error: the profile holds no numeric metrics", file=sys.stderr)
        return 2
    try:
        result = run(profile, records, max(args.top, 1), drops)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.out != "-":
        target = Path(args.out)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    print(report(result))
    if args.out != "-":
        print(f"\nwrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
