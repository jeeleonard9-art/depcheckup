# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed

- `pyproject.toml` is now explicitly reported as *not checked* on Python 3.9 and 3.10, where
  `tomllib` is not available. The behaviour was already fail-open; the wording is clearer and
  it is now covered by tests on every supported version.
- CI: Python 3.9 runs on `ubuntu-24.04`, because `ubuntu-latest` is Ubuntu 26.04 and has no
  3.9 build; macOS covers 3.11-3.13.

## [0.1.0] - 2026-12-27

First release. Read-only checkup, no blocking, no installs.

### Added

- Scans `package.json` (dependencies and devDependencies), `node_modules` (top level, including
  scoped packages), `requirements.txt` (with `-r` includes), `pyproject.toml` (PEP 621 and
  Poetry), and the installed Python environment.
- Three checks per package: hallucinated name (registry 404), suspiciously new first release
  (default: under 30 days), and very low weekly downloads (default: under 100).
- Plain-language report with one section per verdict, each finding explaining *why* it is
  flagged and *what to do*, plus `--json` output for agents and CI.
- Fail-open behaviour: network errors, HTTP errors, invalid JSON and unexpected response shapes
  are reported as "could not check" and never as danger.
- Packages installed from a local directory, URL or VCS are skipped using PEP 610 metadata.
- Respects `npm_config_registry`, `PIP_INDEX_URL` and `UV_INDEX_URL`, and names the source it
  queried in every verdict.
- Options: `--json`, `--offline`, `--no-installed`, `--min-age-days`, `--min-weekly-downloads`,
  `--jobs`, `--timeout`, `--version`.
- Exit codes: `0` no danger, `1` at least one package the registry does not have, `2` usage or
  internal error. Unknown and skipped findings never change the exit code.
