"""Render a checkup as a plain-language report or as JSON."""

from __future__ import annotations

import json
from typing import Dict, List

from depcheckup import __version__
from depcheckup.checkup import Checkup
from depcheckup.models import (
    LEVEL_DANGER,
    LEVEL_OK,
    LEVEL_SKIPPED,
    LEVEL_SUSPICIOUS,
    LEVEL_UNKNOWN,
)

SECTION_TITLES: Dict[str, str] = {
    LEVEL_DANGER: "DANGER - the registry does not have this package",
    LEVEL_SUSPICIOUS: "SUSPICIOUS - worth a look before you install",
    LEVEL_UNKNOWN: "COULD NOT CHECK - nothing was verified",
    LEVEL_SKIPPED: "SKIPPED - not a package from a public registry",
    LEVEL_OK: "LOOKS FINE",
}

SECTION_ORDER = [LEVEL_DANGER, LEVEL_SUSPICIOUS, LEVEL_UNKNOWN, LEVEL_SKIPPED, LEVEL_OK]


def _counts(checkup: Checkup) -> Dict[str, int]:
    counts = {level: 0 for level in SECTION_ORDER}
    for finding in checkup.findings:
        counts[finding.level] = counts.get(finding.level, 0) + 1
    return counts


def render_text(checkup: Checkup) -> str:
    lines: List[str] = []
    lines.append(f"depcheckup {__version__} - read-only dependency checkup")
    lines.append(f"Root: {checkup.root}")
    lines.append(f"Scanned: {', '.join(checkup.scanned) if checkup.scanned else 'nothing'}")

    if checkup.registry_sources:
        sources = ", ".join(
            f"{ecosystem} {url}" for ecosystem, url in sorted(checkup.registry_sources.items())
        )
        lines.append(f"Checked against: {sources}")
    else:
        lines.append("Checked against: nothing (offline)")

    thresholds = checkup.thresholds
    lines.append(
        "Thresholds: first published less than "
        f"{thresholds.min_age_days} days ago = suspicious; fewer than "
        f"{thresholds.min_weekly_downloads} downloads last week = suspicious"
    )
    if checkup.interpreter:
        lines.append(f"Interpreter: {checkup.interpreter}")
    lines.append("")

    if not checkup.findings:
        lines.append("Nothing to check.")
        lines.append("")

    for level in SECTION_ORDER:
        group = [finding for finding in checkup.findings if finding.level == level]
        if not group:
            continue
        lines.append(f"{SECTION_TITLES[level]} ({len(group)})")
        for finding in group:
            requirement = finding.requirement
            lines.append(f"  {requirement.name} ({requirement.ecosystem}, {requirement.source})")
            lines.append(f"    Why: {finding.why}")
            lines.append(f"    What to do: {finding.advice}")
        lines.append("")

    if checkup.notes:
        lines.append("Notes:")
        for note in checkup.notes:
            lines.append(f"  - {note}")
        lines.append("")

    counts = _counts(checkup)
    summary = ", ".join(f"{counts[level]} {level}" for level in SECTION_ORDER if counts[level])
    lines.append(f"Summary: {summary or 'nothing to report'}")
    lines.append(f"Exit code: {checkup.exit_code}")
    return "\n".join(lines) + "\n"


def render_json(checkup: Checkup) -> str:
    payload = {
        "tool": "depcheckup",
        "version": __version__,
        "root": checkup.root,
        "offline": checkup.offline,
        "exit_code": checkup.exit_code,
        "thresholds": {
            "min_age_days": checkup.thresholds.min_age_days,
            "min_weekly_downloads": checkup.thresholds.min_weekly_downloads,
        },
        "registries": checkup.registry_sources,
        "scanned": checkup.scanned,
        "interpreter": checkup.interpreter,
        "notes": checkup.notes,
        "summary": _counts(checkup),
        "results": [
            {
                "name": finding.requirement.name,
                "ecosystem": finding.requirement.ecosystem,
                "source": finding.requirement.source,
                "level": finding.level,
                "code": finding.code,
                "why": finding.why,
                "advice": finding.advice,
                "checks": finding.checks,
                "age_days": finding.age_days,
                "weekly_downloads": finding.weekly_downloads,
                "registry": finding.registry_source,
            }
            for finding in checkup.findings
        ],
    }
    return json.dumps(payload, indent=2) + "\n"
