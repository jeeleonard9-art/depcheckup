"""The three checks, the verdict levels and the exit-code rule.

Rule under test: only an explicit registry 404 is danger. Everything that could
not be verified is `unknown` and must never escalate.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from depcheckup.checks import Thresholds, evaluate, exit_code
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
    PackageFacts,
    Requirement,
)

NOW = datetime(2026, 12, 27, 12, 0, 0, tzinfo=timezone.utc)
THRESHOLDS = Thresholds(min_age_days=30, min_weekly_downloads=100)


def req(name="left-pad", ecosystem="npm", resolved=True, skip_reason=""):
    return Requirement(
        name=name,
        ecosystem=ecosystem,
        source="package.json",
        resolved=resolved,
        skip_reason=skip_reason,
    )


def facts(
    exists=True,
    first_release=datetime(2015, 3, 1, tzinfo=timezone.utc),
    weekly_downloads=5000,
    errors=None,
):
    return PackageFacts(
        ecosystem="npm",
        name="left-pad",
        queried_name="left-pad",
        source="https://registry.npmjs.org",
        exists=exists,
        first_release=first_release,
        weekly_downloads=weekly_downloads,
        errors=list(errors or []),
    )


# --- not found: the only danger ---------------------------------------------


def test_registry_404_is_danger_and_exits_1():
    finding = evaluate(req(), facts(exists=False), THRESHOLDS, NOW)

    assert finding.level == LEVEL_DANGER
    assert finding.code == CODE_NOT_FOUND
    assert exit_code([finding]) == 1
    # Plain language: what, why, what to do.
    assert "left-pad" in finding.why
    assert finding.advice


def test_not_found_wording_does_not_call_the_package_fake():
    finding = evaluate(req(), facts(exists=False), THRESHOLDS, NOW)

    lowered = finding.why.lower()
    assert "could not find" in lowered or "no package named" in lowered
    assert "fake" not in lowered


# --- suspicious signals ------------------------------------------------------


def test_brand_new_package_is_suspicious_not_danger():
    recent = NOW - timedelta(days=10)

    finding = evaluate(req(), facts(first_release=recent), THRESHOLDS, NOW)

    assert finding.level == LEVEL_SUSPICIOUS
    assert finding.code == CODE_TOO_NEW
    assert "10" in finding.why
    assert exit_code([finding]) == 0


def test_low_downloads_is_suspicious_not_danger():
    finding = evaluate(req(), facts(weekly_downloads=12), THRESHOLDS, NOW)

    assert finding.level == LEVEL_SUSPICIOUS
    assert finding.code == CODE_LOW_DOWNLOADS
    assert "12" in finding.why
    assert exit_code([finding]) == 0


def test_both_signals_are_reported_together():
    finding = evaluate(
        req(),
        facts(first_release=NOW - timedelta(days=3), weekly_downloads=4),
        THRESHOLDS,
        NOW,
    )

    assert finding.level == LEVEL_SUSPICIOUS
    codes = {c["code"] for c in finding.checks}
    assert codes == {CODE_TOO_NEW, CODE_LOW_DOWNLOADS}


@pytest.mark.parametrize("age_days", [30, 31, 3650])
def test_age_at_or_above_threshold_is_fine(age_days):
    finding = evaluate(
        req(), facts(first_release=NOW - timedelta(days=age_days)), THRESHOLDS, NOW
    )

    assert finding.level == LEVEL_OK


@pytest.mark.parametrize("downloads", [100, 101, 10_000_000])
def test_downloads_at_or_above_threshold_are_fine(downloads):
    finding = evaluate(req(), facts(weekly_downloads=downloads), THRESHOLDS, NOW)

    assert finding.level == LEVEL_OK


def test_healthy_package_is_ok_and_exits_0():
    finding = evaluate(req(), facts(), THRESHOLDS, NOW)

    assert finding.level == LEVEL_OK
    assert finding.code == ""
    assert exit_code([finding]) == 0


def test_thresholds_are_overridable():
    strict = Thresholds(min_age_days=3650, min_weekly_downloads=1_000_000)

    finding = evaluate(req(), facts(), strict, NOW)

    assert finding.level == LEVEL_SUSPICIOUS


# --- fail-open: unknown is never danger --------------------------------------


def test_unreachable_registry_is_unknown_and_exits_0():
    unreachable = facts(exists=None, first_release=None, weekly_downloads=None)
    unreachable.errors = ["network error: timed out"]

    finding = evaluate(req(), unreachable, THRESHOLDS, NOW)

    assert finding.level == LEVEL_UNKNOWN
    assert finding.code == CODE_UNKNOWN
    assert "timed out" in finding.why
    assert exit_code([finding]) == 0


def test_missing_facts_object_is_unknown():
    finding = evaluate(req(), None, THRESHOLDS, NOW)

    assert finding.level == LEVEL_UNKNOWN
    assert exit_code([finding]) == 0


def test_existing_package_with_unknown_downloads_is_unknown():
    finding = evaluate(req(), facts(weekly_downloads=None), THRESHOLDS, NOW)

    assert finding.level == LEVEL_UNKNOWN
    assert finding.code == CODE_UNKNOWN
    assert "download" in finding.why.lower()
    assert exit_code([finding]) == 0


def test_existing_package_with_unknown_release_date_is_unknown():
    finding = evaluate(req(), facts(first_release=None), THRESHOLDS, NOW)

    assert finding.level == LEVEL_UNKNOWN
    assert "release" in finding.why.lower() or "published" in finding.why.lower()
    assert exit_code([finding]) == 0


def test_suspicious_signal_wins_over_unknown_signal():
    finding = evaluate(req(), facts(weekly_downloads=3, first_release=None), THRESHOLDS, NOW)

    assert finding.level == LEVEL_SUSPICIOUS
    assert finding.code == CODE_LOW_DOWNLOADS


# --- skipped: not a registry package -----------------------------------------


def test_unresolved_requirement_is_skipped_without_registry_lookup():
    requirement = req(name="local-lib", resolved=False, skip_reason="local path dependency")

    finding = evaluate(requirement, None, THRESHOLDS, NOW)

    assert finding.level == LEVEL_SKIPPED
    assert finding.code == CODE_SKIPPED
    assert "local path dependency" in finding.why
    assert exit_code([finding]) == 0


# --- exit code ---------------------------------------------------------------


def test_exit_code_is_1_only_when_a_danger_exists():
    danger = evaluate(req("ghost"), facts(exists=False), THRESHOLDS, NOW)
    suspicious = evaluate(
        req("fresh"), facts(first_release=NOW - timedelta(days=1)), THRESHOLDS, NOW
    )
    unknown = evaluate(req("offline"), None, THRESHOLDS, NOW)
    ok = evaluate(req("solid"), facts(), THRESHOLDS, NOW)

    assert exit_code([suspicious, unknown, ok]) == 0
    assert exit_code([suspicious, unknown, danger, ok]) == 1
    assert exit_code([]) == 0
