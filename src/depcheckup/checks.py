"""The three checks and the verdict rules.

Only an explicit registry 404 is `danger`. Everything that could not be
verified is `unknown`; unresolved dependencies are `skipped`. Neither can
change the exit code.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Iterable, List, Optional

from depcheckup.models import (
    CODE_LOW_DOWNLOADS,
    CODE_NOT_FOUND,
    CODE_SKIPPED,
    CODE_TOO_NEW,
    CODE_UNKNOWN,
    LEVEL_DANGER,
    LEVEL_OK,
    LEVEL_SKIPPED,
    LEVEL_SUSPICIOUS,
    LEVEL_UNKNOWN,
    Finding,
    PackageFacts,
    Requirement,
)


@dataclass(frozen=True)
class Thresholds:
    min_age_days: int = 30
    min_weekly_downloads: int = 100


def evaluate(
    requirement: Requirement,
    facts: Optional[PackageFacts],
    thresholds: Thresholds,
    now: datetime,
) -> Finding:
    name = requirement.name
    source = facts.source if facts is not None else ""

    if not requirement.resolved:
        why = (
            f"{name} is not a package from a public registry "
            f"({requirement.skip_reason}), so there is nothing to look up."
        )
        advice = "Check it yourself: open the location it points at and confirm you trust it."
        return Finding(
            requirement=requirement,
            level=LEVEL_SKIPPED,
            code=CODE_SKIPPED,
            why=why,
            advice=advice,
            checks=[{"code": CODE_SKIPPED, "level": LEVEL_SKIPPED, "why": why}],
            registry_source=source,
        )

    if facts is None or facts.exists is None:
        if facts is None:
            why = (
                f"depcheckup could not check {name}: "
                f"no registry was available for {requirement.ecosystem}."
            )
        else:
            reason = "; ".join(facts.errors) or "the registry did not answer"
            why = f"depcheckup could not check {name} on {facts.source}: {reason}."
        advice = (
            "Nothing was verified, so treat this package as unchecked. "
            "Re-run when the registry is reachable, or look it up by hand."
        )
        return Finding(
            requirement=requirement,
            level=LEVEL_UNKNOWN,
            code=CODE_UNKNOWN,
            why=why,
            advice=advice,
            checks=[{"code": CODE_UNKNOWN, "level": LEVEL_UNKNOWN, "why": why}],
            registry_source=source,
        )

    if facts.exists is False:
        why = (
            f"{facts.source} has no package named {name}. Either the name is misspelled, "
            "or an AI assistant invented it - that is how hallucinated packages get installed."
        )
        advice = (
            "Check the project's own documentation for the real name before installing. "
            "If your team uses a private registry this can be normal: "
            f"depcheckup asked {facts.source}."
        )
        return Finding(
            requirement=requirement,
            level=LEVEL_DANGER,
            code=CODE_NOT_FOUND,
            why=why,
            advice=advice,
            checks=[{"code": CODE_NOT_FOUND, "level": LEVEL_DANGER, "why": why}],
            registry_source=source,
        )

    checks: List[dict] = []
    suspicious: List[str] = []
    unknown: List[str] = []
    age_days: Optional[int] = None

    if facts.first_release is None:
        note = "the registry did not report a first release date"
        unknown.append(note)
        checks.append({"code": CODE_UNKNOWN, "level": LEVEL_UNKNOWN, "why": note})
    else:
        age_days = max((now - facts.first_release).days, 0)
        if age_days < thresholds.min_age_days:
            note = (
                f"it was first published {age_days} days ago, "
                f"newer than the {thresholds.min_age_days}-day threshold"
            )
            suspicious.append(note)
            checks.append({"code": CODE_TOO_NEW, "level": LEVEL_SUSPICIOUS, "why": note})

    if facts.weekly_downloads is None:
        note = "weekly download counts were not available"
        unknown.append(note)
        checks.append({"code": CODE_UNKNOWN, "level": LEVEL_UNKNOWN, "why": note})
    elif facts.weekly_downloads < thresholds.min_weekly_downloads:
        note = (
            f"it had only {facts.weekly_downloads} downloads in the last week, "
            f"below the {thresholds.min_weekly_downloads} threshold"
        )
        suspicious.append(note)
        checks.append({"code": CODE_LOW_DOWNLOADS, "level": LEVEL_SUSPICIOUS, "why": note})

    if suspicious:
        code = next(
            (entry["code"] for entry in checks if entry["level"] == LEVEL_SUSPICIOUS),
            CODE_UNKNOWN,
        )
        why = f"{name} exists on {facts.source}, but " + "; ".join(suspicious) + "."
        if unknown:
            why += " Also, " + "; ".join(unknown) + "."
        advice = (
            "Open the package page before you install it: check who publishes it, whether it "
            "links to a source repository, and whether the name is what you expected. "
            "If it is your own package or an internal one, you can ignore this."
        )
        return Finding(
            requirement=requirement,
            level=LEVEL_SUSPICIOUS,
            code=code,
            why=why,
            advice=advice,
            checks=checks,
            age_days=age_days,
            weekly_downloads=facts.weekly_downloads,
            registry_source=source,
        )

    if unknown:
        why = (
            f"{name} exists on {facts.source}, but depcheckup could not finish the checkup: "
            + "; ".join(unknown)
            + "."
        )
        advice = (
            "The package exists and nothing looked unusual in what was checked, "
            "but part of the checkup is missing. Re-run later for a complete result."
        )
        return Finding(
            requirement=requirement,
            level=LEVEL_UNKNOWN,
            code=CODE_UNKNOWN,
            why=why,
            advice=advice,
            checks=checks,
            age_days=age_days,
            weekly_downloads=facts.weekly_downloads,
            registry_source=source,
        )

    why = (
        f"{name} exists on {facts.source}, was first published {age_days} days ago "
        f"and had {facts.weekly_downloads} downloads in the last week."
    )
    return Finding(
        requirement=requirement,
        level=LEVEL_OK,
        code="",
        why=why,
        advice="Nothing looked unusual. No action needed.",
        checks=[],
        age_days=age_days,
        weekly_downloads=facts.weekly_downloads,
        registry_source=source,
    )


def exit_code(findings: Iterable[Finding]) -> int:
    """0 = no danger, 1 = at least one package the registry does not have."""
    return 1 if any(finding.level == LEVEL_DANGER for finding in findings) else 0
