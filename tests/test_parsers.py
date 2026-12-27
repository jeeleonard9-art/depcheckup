"""Dependency-file parsing and name normalisation."""

from __future__ import annotations

import json
import sys

import pytest

from depcheckup import parsers as parsers_module
from depcheckup.parsers import (
    SourceError,
    direct_url_reason,
    installed_python_packages,
    is_valid_npm_name,
    normalize_pypi_name,
    parse_package_json,
    parse_pyproject,
    parse_requirements_txt,
    scan_node_modules,
)

# tomllib is part of the standard library from Python 3.11 onwards.
TOMLLIB_AVAILABLE = sys.version_info >= (3, 11)


def names(parsed):
    return [r.name for r in parsed.requirements]


# --- npm: package.json -------------------------------------------------------


def test_package_json_reads_dependencies_and_dev_dependencies(tmp_path):
    path = tmp_path / "package.json"
    path.write_text(
        json.dumps(
            {
                "name": "demo",
                "dependencies": {"left-pad": "^1.3.0", "@scope/pkg": "2.0.0"},
                "devDependencies": {"vitest": "^2.0.0"},
            }
        )
    )

    parsed = parse_package_json(path)

    assert sorted(names(parsed)) == ["@scope/pkg", "left-pad", "vitest"]
    assert {r.ecosystem for r in parsed.requirements} == {"npm"}
    assert {r.source for r in parsed.requirements} == {"package.json"}
    assert all(r.resolved for r in parsed.requirements)


def test_package_json_marks_non_registry_specs_as_unresolved(tmp_path):
    path = tmp_path / "package.json"
    path.write_text(
        json.dumps(
            {
                "dependencies": {
                    "local-lib": "file:../local-lib",
                    "mono": "workspace:*",
                    "linked": "link:../linked",
                    "from-git": "git+https://github.com/o/r.git",
                    "gh-short": "github:o/r",
                    "aliased": "npm:real-pkg@1.0.0",
                    "tarball": "https://example.com/pkg.tgz",
                    "fine": "^1.0.0",
                }
            }
        )
    )

    parsed = parse_package_json(path)

    unresolved = {r.name: r for r in parsed.requirements if not r.resolved}
    assert set(unresolved) == {
        "local-lib",
        "mono",
        "linked",
        "from-git",
        "gh-short",
        "aliased",
        "tarball",
    }
    assert all(r.skip_reason for r in unresolved.values())
    assert [r.name for r in parsed.requirements if r.resolved] == ["fine"]


def test_package_json_skips_invalid_names_and_non_string_versions(tmp_path):
    path = tmp_path / "package.json"
    path.write_text(
        json.dumps(
            {
                "dependencies": {
                    "ok": "1.0.0",
                    "Bad Name": "1.0.0",
                    "..": "1.0.0",
                    "weird": {"version": "1.0.0"},
                }
            }
        )
    )

    parsed = parse_package_json(path)

    assert names(parsed) == ["ok"]
    assert any("Bad Name" in note for note in parsed.notes)


def test_package_json_invalid_json_raises_source_error(tmp_path):
    path = tmp_path / "package.json"
    path.write_text("{not json")

    with pytest.raises(SourceError):
        parse_package_json(path)


def test_package_json_without_dependency_fields_is_empty(tmp_path):
    path = tmp_path / "package.json"
    path.write_text(json.dumps({"name": "demo", "version": "1.0.0"}))

    parsed = parse_package_json(path)

    assert parsed.requirements == []


# --- npm: node_modules -------------------------------------------------------


def test_node_modules_scan_reads_top_level_and_scoped_packages(tmp_path):
    modules = tmp_path / "node_modules"
    (modules / "left-pad").mkdir(parents=True)
    (modules / "@scope" / "pkg").mkdir(parents=True)
    (modules / ".bin").mkdir()
    (modules / ".package-lock.json").write_text("{}")
    (modules / "not-a-dir.txt").write_text("x")

    parsed = scan_node_modules(modules)

    assert sorted(names(parsed)) == ["@scope/pkg", "left-pad"]
    assert {r.source for r in parsed.requirements} == {"node_modules"}


def test_node_modules_missing_directory_is_empty(tmp_path):
    parsed = scan_node_modules(tmp_path / "nope")

    assert parsed.requirements == []


# --- PyPI: requirements.txt --------------------------------------------------


def test_requirements_txt_strips_versions_extras_and_markers(tmp_path):
    path = tmp_path / "requirements.txt"
    path.write_text(
        "\n".join(
            [
                "# comment",
                "",
                "requests==2.31.0",
                "Flask[async]>=2,<3",
                'urllib3 ; python_version < "3.10"',
                "rich~=13.0",
                "pytest===8.0.0",
            ]
        )
    )

    parsed = parse_requirements_txt(path)

    assert sorted(names(parsed)) == ["Flask", "pytest", "requests", "rich", "urllib3"]
    assert all(r.ecosystem == "pypi" for r in parsed.requirements)
    assert all(r.resolved for r in parsed.requirements)


def test_requirements_txt_marks_urls_git_and_paths_as_unresolved(tmp_path):
    path = tmp_path / "requirements.txt"
    path.write_text(
        "\n".join(
            [
                "pkg @ https://example.com/pkg.whl",
                "git+https://github.com/o/r.git#egg=thing",
                "./local/wheel",
                "../other",
                "-e .",
                "-e git+https://github.com/o/r2.git#egg=other",
                "fine==1.0",
            ]
        )
    )

    parsed = parse_requirements_txt(path)

    unresolved = {r.name for r in parsed.requirements if not r.resolved}
    assert unresolved == {"pkg", "thing", "./local/wheel", "../other", ".", "other"}
    assert all(r.skip_reason for r in parsed.requirements if not r.resolved)
    assert [r.name for r in parsed.requirements if r.resolved] == ["fine"]


def test_requirements_txt_follows_r_includes(tmp_path):
    (tmp_path / "base.txt").write_text("requests==2.31.0\n")
    (tmp_path / "requirements.txt").write_text("-r base.txt\nrich\n")

    parsed = parse_requirements_txt(tmp_path / "requirements.txt")

    assert sorted(names(parsed)) == ["requests", "rich"]


def test_requirements_txt_missing_include_is_a_note_not_a_crash(tmp_path):
    path = tmp_path / "requirements.txt"
    path.write_text("-r missing.txt\nrich\n")

    parsed = parse_requirements_txt(path)

    assert names(parsed) == ["rich"]
    assert any("missing.txt" in note for note in parsed.notes)


def test_requirements_txt_ignores_option_lines(tmp_path):
    path = tmp_path / "requirements.txt"
    path.write_text(
        "\n".join(
            [
                "--index-url https://example.com/simple",
                "--extra-index-url https://example.com/extra",
                "--find-links ./wheels",
                "requests",
            ]
        )
    )

    parsed = parse_requirements_txt(path)

    assert names(parsed) == ["requests"]


def test_requirements_txt_handles_line_continuations(tmp_path):
    path = tmp_path / "requirements.txt"
    path.write_text("requests==2.31.0 \\\n    --hash=sha256:abc\nrich\n")

    parsed = parse_requirements_txt(path)

    assert sorted(names(parsed)) == ["requests", "rich"]


# --- PyPI: pyproject.toml ----------------------------------------------------

PYPROJECT = """
[project]
name = "demo"
dependencies = ["requests>=2", "rich[jupyter]"]

[project.optional-dependencies]
dev = ["pytest>=7"]

[tool.poetry.dependencies]
python = "^3.9"
flask = "^3.0"
local-thing = { path = "../thing" }
git-thing = { git = "https://github.com/o/r.git" }

[tool.poetry.group.lint.dependencies]
ruff = "^0.6"
"""


@pytest.mark.skipif(not TOMLLIB_AVAILABLE, reason="tomllib ships with Python 3.11+")
def test_pyproject_reads_pep621_and_poetry_sections(tmp_path):
    path = tmp_path / "pyproject.toml"
    path.write_text(PYPROJECT)

    parsed = parse_pyproject(path)

    resolved = sorted(r.name for r in parsed.requirements if r.resolved)
    assert resolved == ["flask", "pytest", "requests", "rich", "ruff"]

    unresolved = {r.name for r in parsed.requirements if not r.resolved}
    assert unresolved == {"local-thing", "git-thing"}


@pytest.mark.skipif(not TOMLLIB_AVAILABLE, reason="tomllib ships with Python 3.11+")
def test_pyproject_invalid_toml_raises_source_error(tmp_path):
    path = tmp_path / "pyproject.toml"
    path.write_text("[project\nname = ")

    with pytest.raises(SourceError):
        parse_pyproject(path)


def test_pyproject_without_tomllib_is_reported_as_not_checked(tmp_path, monkeypatch):
    """Python 3.9 and 3.10 have no tomllib: the file is skipped, never guessed at."""
    monkeypatch.setattr(parsers_module, "tomllib", None)
    path = tmp_path / "pyproject.toml"
    path.write_text(PYPROJECT)

    with pytest.raises(SourceError) as excinfo:
        parse_pyproject(path)

    message = str(excinfo.value)
    assert "not checked" in message
    assert "3.11" in message


# --- installed environment ---------------------------------------------------


def test_installed_python_packages_reports_this_interpreter():
    parsed = installed_python_packages()

    assert parsed.requirements, "the running interpreter always has packages"
    assert all(r.ecosystem == "pypi" for r in parsed.requirements)
    assert "installed" in parsed.label
    # Anything not resolved must explain itself, so it is skipped rather than
    # reported as a package PyPI does not have.
    assert all(r.skip_reason for r in parsed.requirements if not r.resolved)
    assert any(r.resolved for r in parsed.requirements)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("", ""),
        ("not json", ""),
        (json.dumps({"url": "https://example.com/pkg.whl"}), "direct URL"),
        (json.dumps({"dir_info": {"editable": True}}), "local directory"),
        (json.dumps({"vcs_info": {"vcs": "git"}}), "version control"),
        (json.dumps({"archive_info": {}}), ""),
    ],
)
def test_direct_url_reason_detects_non_pypi_installs(raw, expected):
    assert expected in direct_url_reason(raw)


# --- name handling -----------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Requests", "requests"),
        ("Flask_Login", "flask-login"),
        ("zope.interface", "zope-interface"),
        ("a--b__c", "a-b-c"),
    ],
)
def test_normalize_pypi_name(raw, expected):
    assert normalize_pypi_name(raw) == expected


@pytest.mark.parametrize(
    ("name", "valid"),
    [
        ("left-pad", True),
        ("@scope/pkg", True),
        ("@scope/pkg-name", True),
        ("", False),
        ("..", False),
        ("Bad Name", False),
        ("has/slash", False),
        ("http://x", False),
    ],
)
def test_is_valid_npm_name(name, valid):
    assert is_valid_npm_name(name) is valid
