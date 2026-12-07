#!/usr/bin/env python3
"""Self-check for what the skills ship. Run: python3 scripts/test_skills.py

The two estimation skills are installed one folder at a time, so they cannot
import each other. What keeps them in step is checked here instead: one contract
copied byte for byte, scripts that pass their own self-test, shipped records that
the shipped validator accepts, and references that name every key the contract
lists. Plain asserts, no framework.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILLS = ROOT / "skills"


def load(path: Path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_contract_copies_are_identical() -> None:
    copies = sorted(SKILLS.glob("*/assets/contract.json"))
    assert len(copies) >= 2, "expected a contract copy in each estimation skill"
    first = copies[0].read_bytes()
    for other in copies[1:]:
        assert other.read_bytes() == first, (
            f"{other.relative_to(ROOT)} differs from {copies[0].relative_to(ROOT)}: edit one copy, "
            "then copy it over the others"
        )
    json.loads(first)


def test_every_bundled_script_passes_its_self_test() -> None:
    scripts = sorted(SKILLS.glob("*/scripts/*.py"))
    assert scripts, "no bundled scripts found"
    for script in scripts:
        done = subprocess.run(
            [sys.executable, str(script), "--self-test"],
            capture_output=True,
            text=True,
            timeout=300,
        )
        assert done.returncode == 0, f"{script.relative_to(ROOT)}:\n{done.stdout}{done.stderr}"


def test_shipped_records_pass_the_shipped_validator() -> None:
    records = sorted(SKILLS.glob("*/assets/reference-records/*.json"))
    assert records, "no reference records found"
    validator = SKILLS / "log-project" / "scripts" / "record.py"
    done = subprocess.run(
        [sys.executable, str(validator), "validate", *map(str, records), "--no-terms"],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert "warning:" not in done.stdout, done.stdout
    for record in records:
        effort = json.loads(record.read_text("utf-8"))["effort"]
        assert effort["method"] != "timesheet", (
            f"{record.name}: a shipped record must never calibrate"
        )


def test_scope_units_agree_across_skills() -> None:
    measure = load(SKILLS / "estimate-project" / "scripts" / "measure.py")
    estimate = load(SKILLS / "estimate-project" / "scripts" / "estimate.py")
    counts = {k: v for k, v in measure.REFERENCE.items() if k in measure.SCOPE_WEIGHTS}
    assert measure.scope_units(counts) == estimate.scope_units(counts) == 314.75
    anchor = estimate.ANCHOR
    assert anchor["scope_units"] == 314.75 and anchor["mandays"] == sum(
        estimate.CONTRACT["phase_parts"].values()
    )


def test_references_name_every_contract_key() -> None:
    contract = json.loads(
        (SKILLS / "estimate-project" / "assets" / "contract.json").read_text("utf-8")
    )
    groups, measured = contract["metric_groups"], contract["measured_groups"]
    catalog = (SKILLS / "estimate-project" / "references" / "metrics-catalog.md").read_text("utf-8")
    drivers = (SKILLS / "estimate-project" / "references" / "effort-drivers.md").read_text("utf-8")
    driver_catalog = (SKILLS / "estimate-project" / "references" / "driver-catalog.md").read_text(
        "utf-8"
    )
    record_format = (SKILLS / "log-project" / "references" / "record-format.md").read_text("utf-8")
    for group, keys in groups.items():
        text, where = (
            (catalog, "metrics-catalog.md")
            if group in measured
            else (driver_catalog, "driver-catalog.md")
        )
        missing = [k for k in keys if f"`{k}`" not in text]
        assert not missing, f"{where} does not document {group} keys: {missing}"
    for factor in contract["factors"]:
        assert f"`{factor}`" in drivers and f"`{factor}`" in record_format, (
            f"factor {factor} is undocumented"
        )


def main() -> int:
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for test in tests:
        test()
        print(f"ok  {test.__name__}")
    print(f"OK: {len(tests)} passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
