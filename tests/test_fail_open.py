"""Fail-open matrix.

Every branch that cannot be verified must end as `unknown` or `skipped`, must be
explained in plain language, and must never influence the exit code.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from conftest import (
    NPM_BASE,
    NPM_DL,
    PYPI_BASE,
    PYPI_STATS,
    FakeTransport,
    Response,
    TransportError,
    npm_downloads,
    npm_packument,
    pypi_json,
)
from depcheckup import parsers as parsers_module
from depcheckup.checks import Thresholds, evaluate, exit_code
from depcheckup.checkup import run_checkup
from depcheckup.models import LEVEL_DANGER, LEVEL_SKIPPED, LEVEL_UNKNOWN, Requirement
from depcheckup.registries import NpmRegistry, PyPIRegistry

NOW = datetime(2026, 12, 27, 12, 0, 0, tzinfo=timezone.utc)
THRESHOLDS = Thresholds()

FAILURES = {
    "timeout": TransportError("timed out"),
    "dns": TransportError("name resolution failed"),
    "http-500": Response(500, "boom"),
    "http-503": Response(503, "upstream down"),
    "http-429": Response(429, "slow down"),
    "invalid-json": Response(200, "<html>maintenance</html>"),
    "wrong-shape": Response(200, json.dumps({"unexpected": True})),
    "empty-body": Response(200, ""),
}


def requirement(name="left-pad"):
    return Requirement(name=name, ecosystem="npm", source="package.json")


@pytest.mark.parametrize("failure", FAILURES.values(), ids=list(FAILURES))
def test_npm_existence_failure_is_unknown_and_never_danger(failure):
    transport = FakeTransport({f"{NPM_BASE}/left-pad": failure}, default=Response(500, ""))

    facts = NpmRegistry(transport=transport).facts("left-pad")
    finding = evaluate(requirement(), facts, THRESHOLDS, NOW)

    assert finding.level == LEVEL_UNKNOWN
    assert finding.why
    assert finding.advice
    assert exit_code([finding]) == 0


@pytest.mark.parametrize("failure", FAILURES.values(), ids=list(FAILURES))
def test_pypi_existence_failure_is_unknown_and_never_danger(failure):
    transport = FakeTransport(
        {f"{PYPI_BASE}/pypi/requests/json": failure}, default=Response(500, "")
    )

    facts = PyPIRegistry(transport=transport).facts("requests")
    finding = evaluate(
        Requirement(name="requests", ecosystem="pypi", source="requirements.txt"),
        facts,
        THRESHOLDS,
        NOW,
    )

    assert finding.level == LEVEL_UNKNOWN
    assert exit_code([finding]) == 0


@pytest.mark.parametrize("failure", FAILURES.values(), ids=list(FAILURES))
def test_downloads_failure_downgrades_to_unknown_not_danger(failure):
    transport = FakeTransport(
        {f"{NPM_BASE}/left-pad": npm_packument("left-pad"), f"{NPM_DL}/left-pad": failure}
    )

    facts = NpmRegistry(transport=transport).facts("left-pad")
    finding = evaluate(requirement(), facts, THRESHOLDS, NOW)

    assert facts.exists is True
    assert finding.level == LEVEL_UNKNOWN
    assert exit_code([finding]) == 0


def test_pypistats_failure_downgrades_to_unknown_not_danger():
    transport = FakeTransport(
        {
            f"{PYPI_BASE}/pypi/requests/json": pypi_json("requests"),
            f"{PYPI_STATS}/requests/recent": TransportError("connection reset"),
        }
    )

    facts = PyPIRegistry(transport=transport).facts("requests")
    finding = evaluate(
        Requirement(name="requests", ecosystem="pypi", source="requirements.txt"),
        facts,
        THRESHOLDS,
        NOW,
    )

    assert finding.level == LEVEL_UNKNOWN
    assert exit_code([finding]) == 0


# --- project level -----------------------------------------------------------


def write_package_json(tmp_path, dependencies):
    (tmp_path / "package.json").write_text(json.dumps({"dependencies": dependencies}))


def test_offline_run_reports_everything_unknown_and_exits_0(tmp_path):
    write_package_json(tmp_path, {"left-pad": "^1.0.0", "ghostpkg": "^1.0.0"})

    checkup = run_checkup(
        tmp_path, registries={}, thresholds=THRESHOLDS, now=NOW, include_installed=False
    )

    assert checkup.exit_code == 0
    assert [f.level for f in checkup.findings] == [LEVEL_UNKNOWN, LEVEL_UNKNOWN]
    assert any("offline" in note.lower() for note in checkup.notes)


def test_unresolved_dependencies_are_skipped_and_exit_0(tmp_path):
    write_package_json(
        tmp_path,
        {"local": "file:../local", "gitdep": "git+https://github.com/o/r.git"},
    )

    checkup = run_checkup(
        tmp_path, registries={}, thresholds=THRESHOLDS, now=NOW, include_installed=False
    )

    assert checkup.exit_code == 0
    assert {f.level for f in checkup.findings} == {LEVEL_SKIPPED}


def test_mixed_run_keeps_unknown_separate_from_danger(tmp_path):
    write_package_json(tmp_path, {"ghostpkg": "^1.0.0", "left-pad": "^1.0.0"})
    transport = FakeTransport(
        {
            f"{NPM_BASE}/ghostpkg": Response(404, ""),
            f"{NPM_BASE}/left-pad": npm_packument("left-pad"),
            f"{NPM_DL}/left-pad": Response(503, "down"),
        }
    )
    registries = {"npm": NpmRegistry(transport=transport)}

    checkup = run_checkup(
        tmp_path, registries=registries, thresholds=THRESHOLDS, now=NOW, include_installed=False
    )

    levels = {f.requirement.name: f.level for f in checkup.findings}
    assert levels["ghostpkg"] == LEVEL_DANGER
    assert levels["left-pad"] == LEVEL_UNKNOWN
    assert checkup.exit_code == 1


def test_private_registry_404_still_explains_the_source(tmp_path):
    base = "https://npm.internal.example"
    write_package_json(tmp_path, {"internal-pkg": "^1.0.0"})
    transport = FakeTransport({f"{base}/internal-pkg": Response(404, "")})
    registries = {"npm": NpmRegistry(transport=transport, base_url=base)}

    checkup = run_checkup(
        tmp_path, registries=registries, thresholds=THRESHOLDS, now=NOW, include_installed=False
    )

    finding = checkup.findings[0]
    assert finding.level == LEVEL_DANGER
    assert base in finding.why
    assert "private" in finding.advice.lower() or "internal" in finding.advice.lower()


def test_unreadable_dependency_file_becomes_a_note_not_a_crash(tmp_path):
    (tmp_path / "package.json").write_text("{broken json")

    checkup = run_checkup(
        tmp_path, registries={}, thresholds=THRESHOLDS, now=NOW, include_installed=False
    )

    assert checkup.exit_code == 0
    assert any("package.json" in note for note in checkup.notes)


def test_pyproject_without_tomllib_becomes_a_note_not_a_crash(tmp_path, monkeypatch):
    """Python 3.9 / 3.10: no tomllib, so nothing in pyproject.toml is checked."""
    monkeypatch.setattr(parsers_module, "tomllib", None)
    (tmp_path / "pyproject.toml").write_text('[project]\ndependencies = ["requests"]\n')

    checkup = run_checkup(
        tmp_path, registries={}, thresholds=THRESHOLDS, now=NOW, include_installed=False
    )

    assert checkup.exit_code == 0
    assert checkup.findings == []
    assert any("pyproject.toml" in note for note in checkup.notes)


def test_project_without_dependency_files_is_reported_not_crashed(tmp_path):
    checkup = run_checkup(
        tmp_path, registries={}, thresholds=THRESHOLDS, now=NOW, include_installed=False
    )

    assert checkup.exit_code == 0
    assert checkup.findings == []
    assert any("no dependency files" in note.lower() for note in checkup.notes)


def test_concurrent_lookups_produce_the_same_result(tmp_path):
    write_package_json(
        tmp_path,
        {"left-pad": "^1.0.0", "ghostpkg": "^1.0.0", "freshpkg": "^1.0.0"},
    )
    routes = {
        f"{NPM_BASE}/left-pad": npm_packument("left-pad"),
        f"{NPM_DL}/left-pad": npm_downloads(5000),
        f"{NPM_BASE}/ghostpkg": Response(404, ""),
        f"{NPM_BASE}/freshpkg": npm_packument("freshpkg", created="2026-12-20T00:00:00.000Z"),
        f"{NPM_DL}/freshpkg": npm_downloads(5000),
    }

    def build():
        return {
            "npm": NpmRegistry(transport=FakeTransport(dict(routes))),
        }

    serial = run_checkup(
        tmp_path,
        registries=build(),
        thresholds=THRESHOLDS,
        now=NOW,
        include_installed=False,
        jobs=1,
    )
    parallel = run_checkup(
        tmp_path,
        registries=build(),
        thresholds=THRESHOLDS,
        now=NOW,
        include_installed=False,
        jobs=4,
    )

    def shape(checkup):
        return [(f.requirement.name, f.level, f.code) for f in checkup.findings]

    assert shape(serial) == shape(parallel)
    assert parallel.exit_code == 1


def test_unexpected_registry_client_error_is_unknown_not_a_crash(tmp_path):
    write_package_json(tmp_path, {"left-pad": "^1.0.0"})

    class BrokenRegistry:
        base_url = "https://registry.npmjs.org"

        def facts(self, name):
            raise RuntimeError("client exploded")

    checkup = run_checkup(
        tmp_path,
        registries={"npm": BrokenRegistry()},
        thresholds=THRESHOLDS,
        now=NOW,
        include_installed=False,
    )

    assert checkup.exit_code == 0
    assert [f.level for f in checkup.findings] == [LEVEL_UNKNOWN]
    assert any("client exploded" in note for note in checkup.notes)
