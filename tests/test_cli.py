"""CLI behaviour: exit codes, output, and the read-only guarantee.

Exit codes are fixed: 0 = no danger, 1 = at least one package the registry
explicitly does not have (404), 2 = usage or internal error.
"""

from __future__ import annotations

import io
import json
from datetime import datetime, timezone

import depcheckup.cli as cli
from conftest import (
    NPM_BASE,
    NPM_DL,
    PYPI_BASE,
    PYPI_STATS,
    FakeTransport,
    Response,
    npm_downloads,
    npm_packument,
    pypi_json,
    pypi_stats,
)
from depcheckup.registries import NpmRegistry, PyPIRegistry

NOW = datetime(2026, 12, 27, 12, 0, 0, tzinfo=timezone.utc)


class Streams:
    """Minimal stdout/stderr pair backed by StringIO."""

    def __init__(self):
        self.out = io.StringIO()
        self.err = io.StringIO()

    @property
    def stdout(self):
        return self.out.getvalue()

    @property
    def stderr(self):
        return self.err.getvalue()


def run(argv, registries=None, now=NOW):
    streams = Streams()
    code = cli.main(
        argv,
        registries=registries,
        now=now,
        stdout=streams.out,
        stderr=streams.err,
    )
    return code, streams.stdout, streams.stderr


def npm_project(tmp_path, dependencies):
    (tmp_path / "package.json").write_text(json.dumps({"dependencies": dependencies}))
    return tmp_path


def registries_for(routes, pypi_routes=None):
    return {
        "npm": NpmRegistry(transport=FakeTransport(routes)),
        "pypi": PyPIRegistry(transport=FakeTransport(pypi_routes or {})),
    }


def test_exit_1_when_a_package_does_not_exist(tmp_path):
    npm_project(tmp_path, {"ghostpkg": "^1.0.0"})
    registries = registries_for({f"{NPM_BASE}/ghostpkg": Response(404, "")})

    code, out, _ = run(["--no-installed", str(tmp_path)], registries=registries)

    assert code == 1
    assert "ghostpkg" in out
    assert "DANGER" in out


def test_exit_0_when_everything_is_healthy(tmp_path):
    npm_project(tmp_path, {"left-pad": "^1.0.0"})
    registries = registries_for(
        {
            f"{NPM_BASE}/left-pad": npm_packument("left-pad"),
            f"{NPM_DL}/left-pad": npm_downloads(5000),
        }
    )

    code, out, _ = run(["--no-installed", str(tmp_path)], registries=registries)

    assert code == 0
    assert "LOOKS FINE" in out


def test_suspicious_and_unknown_do_not_change_the_exit_code(tmp_path):
    npm_project(tmp_path, {"freshpkg": "^1.0.0", "offlinepkg": "^1.0.0"})
    registries = registries_for(
        {
            f"{NPM_BASE}/freshpkg": npm_packument("freshpkg", created="2026-12-20T00:00:00.000Z"),
            f"{NPM_DL}/freshpkg": npm_downloads(5000),
            f"{NPM_BASE}/offlinepkg": Response(500, "boom"),
        }
    )

    code, out, _ = run(["--no-installed", str(tmp_path)], registries=registries)

    assert code == 0
    assert "SUSPICIOUS" in out
    assert "COULD NOT CHECK" in out


def test_exit_2_for_a_path_that_does_not_exist(tmp_path):
    code, _, err = run([str(tmp_path / "missing")], registries={})

    assert code == 2
    assert "missing" in err


def test_exit_2_for_an_unknown_flag(tmp_path):
    code, _, _ = run(["--definitely-not-a-flag"], registries={})

    assert code == 2


def test_exit_2_for_a_non_numeric_threshold(tmp_path):
    code, _, _ = run(["--min-age-days", "soon"], registries={})

    assert code == 2


def test_exit_2_when_something_breaks_internally(tmp_path, monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("unexpected failure")

    monkeypatch.setattr(cli, "run_checkup", boom)

    code, _, err = run([str(tmp_path)], registries={})

    assert code == 2
    assert "unexpected failure" in err


def test_json_flag_emits_valid_json(tmp_path):
    npm_project(tmp_path, {"ghostpkg": "^1.0.0"})
    registries = registries_for({f"{NPM_BASE}/ghostpkg": Response(404, "")})

    code, out, _ = run(["--json", "--no-installed", str(tmp_path)], registries=registries)

    payload = json.loads(out)
    assert code == 1
    assert payload["exit_code"] == 1
    assert payload["results"][0]["name"] == "ghostpkg"


def test_offline_flag_checks_nothing_and_exits_0(tmp_path):
    npm_project(tmp_path, {"ghostpkg": "^1.0.0", "left-pad": "^1.0.0"})

    code, out, _ = run(["--offline", "--json", str(tmp_path)])

    payload = json.loads(out)
    assert code == 0
    assert payload["results"], "the manifest and the environment are still listed"
    # Nothing is queried, so nothing may be dangerous. Packages that never came
    # from a registry in the first place are skipped, everything else is unknown.
    assert {r["level"] for r in payload["results"]} <= {"unknown", "skipped"}
    assert any(r["level"] == "unknown" for r in payload["results"])


def test_threshold_flags_reach_the_report(tmp_path):
    npm_project(tmp_path, {"left-pad": "^1.0.0"})
    registries = registries_for(
        {
            f"{NPM_BASE}/left-pad": npm_packument("left-pad"),
            f"{NPM_DL}/left-pad": npm_downloads(5000),
        }
    )

    code, out, _ = run(
        [
            "--json",
            "--no-installed",
            "--min-age-days",
            "99999",
            "--min-weekly-downloads",
            "99999999",
            str(tmp_path),
        ],
        registries=registries,
    )

    payload = json.loads(out)
    assert code == 0
    assert payload["thresholds"] == {"min_age_days": 99999, "min_weekly_downloads": 99999999}
    assert payload["results"][0]["level"] == "suspicious"


def test_no_installed_flag_skips_the_environment(tmp_path):
    npm_project(tmp_path, {"left-pad": "^1.0.0"})
    registries = registries_for(
        {
            f"{NPM_BASE}/left-pad": npm_packument("left-pad"),
            f"{NPM_DL}/left-pad": npm_downloads(5000),
        }
    )

    code, out, _ = run(["--json", "--no-installed", str(tmp_path)], registries=registries)

    payload = json.loads(out)
    assert code == 0
    assert all(r["source"] == "package.json" for r in payload["results"])


def test_mixed_ecosystems_are_reported_together(tmp_path):
    npm_project(tmp_path, {"left-pad": "^1.0.0"})
    (tmp_path / "requirements.txt").write_text("requests==2.31.0\n")
    registries = registries_for(
        {
            f"{NPM_BASE}/left-pad": npm_packument("left-pad"),
            f"{NPM_DL}/left-pad": npm_downloads(5000),
        },
        {
            f"{PYPI_BASE}/pypi/requests/json": pypi_json("requests"),
            f"{PYPI_STATS}/requests/recent": pypi_stats(9000),
        },
    )

    code, out, _ = run(["--json", "--no-installed", str(tmp_path)], registries=registries)

    payload = json.loads(out)
    ecosystems = {r["ecosystem"] for r in payload["results"]}
    assert code == 0
    assert ecosystems == {"npm", "pypi"}


def test_installed_environment_is_scanned_by_default(tmp_path):
    npm_project(tmp_path, {"left-pad": "^1.0.0"})
    registries = {
        "npm": NpmRegistry(
            transport=FakeTransport(
                {
                    f"{NPM_BASE}/left-pad": npm_packument("left-pad"),
                    f"{NPM_DL}/left-pad": npm_downloads(5000),
                }
            )
        ),
        # Every PyPI lookup 404s, so any installed package shows up as danger.
        "pypi": PyPIRegistry(transport=FakeTransport({}, default=Response(404, ""))),
    }

    code, out, _ = run(["--json", str(tmp_path)], registries=registries)

    payload = json.loads(out)
    sources = {r["source"] for r in payload["results"]}
    assert code == 1
    assert any(source.startswith("installed packages") for source in sources)


def test_exit_2_for_jobs_below_one(tmp_path):
    code, _, err = run(["--jobs", "0", str(tmp_path)], registries={})

    assert code == 2
    assert "--jobs" in err


def test_version_flag_prints_version_and_exits_0():
    code, out, _ = run(["--version"], registries={})

    assert code == 0
    assert "depcheckup" in out


def test_run_does_not_write_anything_into_the_project(tmp_path):
    npm_project(tmp_path, {"left-pad": "^1.0.0"})
    (tmp_path / "requirements.txt").write_text("requests\n")
    before = {
        p.relative_to(tmp_path).as_posix(): (p.stat().st_size, p.stat().st_mtime_ns)
        for p in tmp_path.rglob("*")
    }
    registries = registries_for(
        {
            f"{NPM_BASE}/left-pad": npm_packument("left-pad"),
            f"{NPM_DL}/left-pad": npm_downloads(5000),
        },
        {
            f"{PYPI_BASE}/pypi/requests/json": pypi_json("requests"),
            f"{PYPI_STATS}/requests/recent": pypi_stats(9000),
        },
    )

    run(["--no-installed", str(tmp_path)], registries=registries)

    after = {
        p.relative_to(tmp_path).as_posix(): (p.stat().st_size, p.stat().st_mtime_ns)
        for p in tmp_path.rglob("*")
    }
    assert before == after


def test_duplicate_package_across_sources_is_reported_once(tmp_path):
    npm_project(tmp_path, {"left-pad": "^1.0.0"})
    modules = tmp_path / "node_modules" / "left-pad"
    modules.mkdir(parents=True)
    registries = registries_for(
        {
            f"{NPM_BASE}/left-pad": npm_packument("left-pad"),
            f"{NPM_DL}/left-pad": npm_downloads(5000),
        }
    )

    code, out, _ = run(["--json", "--no-installed", str(tmp_path)], registries=registries)

    payload = json.loads(out)
    assert code == 0
    assert len(payload["results"]) == 1
    assert "package.json" in payload["results"][0]["source"]
    assert "node_modules" in payload["results"][0]["source"]
