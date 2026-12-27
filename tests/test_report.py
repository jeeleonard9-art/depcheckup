"""Human-readable and machine-readable report rendering."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from depcheckup.checks import Thresholds
from depcheckup.checkup import Checkup
from depcheckup.models import PackageFacts, Requirement
from depcheckup.checks import evaluate
from depcheckup.report import render_json, render_text

NOW = datetime(2026, 12, 27, 12, 0, 0, tzinfo=timezone.utc)


def finding_for(name, exists=True, first_release=None, weekly_downloads=5000, source="npm"):
    requirement = Requirement(name=name, ecosystem="npm", source="package.json")
    facts = PackageFacts(
        ecosystem="npm",
        name=name,
        queried_name=name,
        source=source,
        exists=exists,
        first_release=first_release or datetime(2015, 3, 1, tzinfo=timezone.utc),
        weekly_downloads=weekly_downloads,
        errors=[],
    )
    return evaluate(requirement, facts, Thresholds(), NOW)


def build_checkup(findings, notes=None):
    return Checkup(
        root="/tmp/demo",
        findings=findings,
        notes=list(notes or []),
        scanned=["package.json", "requirements.txt"],
        registry_sources={"npm": "https://registry.npmjs.org", "pypi": "https://pypi.org"},
        thresholds=Thresholds(min_age_days=30, min_weekly_downloads=100),
        interpreter="/usr/bin/python3",
        offline=False,
    )


def test_text_report_has_a_section_per_level():
    findings = [
        finding_for("ghostpkg", exists=False),
        finding_for("freshpkg", first_release=NOW - timedelta(days=2)),
        finding_for("quietpkg", weekly_downloads=3),
        finding_for("solidpkg"),
    ]

    text = render_text(build_checkup(findings))

    assert "DANGER" in text
    assert "SUSPICIOUS" in text
    assert "LOOKS FINE" in text
    assert "ghostpkg" in text
    assert "solidpkg" in text


def test_text_report_explains_why_and_what_to_do():
    text = render_text(build_checkup([finding_for("ghostpkg", exists=False)]))

    assert "Why:" in text
    assert "What to do:" in text
    assert "https://registry.npmjs.org" in text


def test_text_report_separates_unknown_from_danger():
    unknown = evaluate(
        Requirement(name="offlinepkg", ecosystem="npm", source="package.json"),
        None,
        Thresholds(),
        NOW,
    )

    text = render_text(build_checkup([unknown, finding_for("ghostpkg", exists=False)]))

    assert "COULD NOT CHECK" in text
    danger_section = text.split("COULD NOT CHECK")[0]
    assert "offlinepkg" not in danger_section


def test_text_report_lists_skipped_dependencies():
    skipped = evaluate(
        Requirement(
            name="local-lib",
            ecosystem="npm",
            source="package.json",
            resolved=False,
            skip_reason="local path dependency",
        ),
        None,
        Thresholds(),
        NOW,
    )

    text = render_text(build_checkup([skipped]))

    assert "SKIPPED" in text
    assert "local path dependency" in text


def test_text_report_shows_scope_thresholds_and_notes():
    text = render_text(build_checkup([finding_for("solidpkg")], notes=["pyproject.toml not read"]))

    assert "depcheckup" in text
    assert "package.json" in text
    assert "30" in text and "100" in text
    assert "pyproject.toml not read" in text


def test_text_report_for_empty_run_says_so():
    text = render_text(build_checkup([]))

    assert "nothing" in text.lower()


def test_json_report_is_machine_readable():
    findings = [finding_for("ghostpkg", exists=False), finding_for("solidpkg")]

    payload = json.loads(render_json(build_checkup(findings)))

    assert payload["tool"] == "depcheckup"
    assert payload["exit_code"] == 1
    assert payload["thresholds"] == {"min_age_days": 30, "min_weekly_downloads": 100}
    assert payload["summary"]["danger"] == 1
    assert payload["summary"]["ok"] == 1
    by_name = {r["name"]: r for r in payload["results"]}
    assert by_name["ghostpkg"]["level"] == "danger"
    assert by_name["ghostpkg"]["code"] == "not-found"
    assert by_name["ghostpkg"]["why"]
    assert by_name["ghostpkg"]["advice"]
    assert by_name["solidpkg"]["level"] == "ok"
    assert payload["registries"]["npm"] == "https://registry.npmjs.org"
    assert payload["scanned"] == ["package.json", "requirements.txt"]


def test_json_report_never_marks_unknown_as_danger():
    unknown = evaluate(
        Requirement(name="offlinepkg", ecosystem="npm", source="package.json"),
        None,
        Thresholds(),
        NOW,
    )

    payload = json.loads(render_json(build_checkup([unknown])))

    assert payload["exit_code"] == 0
    assert payload["results"][0]["level"] == "unknown"
    assert payload["summary"]["danger"] == 0
