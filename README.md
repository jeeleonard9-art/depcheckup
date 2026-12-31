# depcheckup

[![PyPI version](https://img.shields.io/pypi/v/depcheckup)](https://pypi.org/project/depcheckup/)
[![CI](https://github.com/jeeleonard9-art/depcheckup/actions/workflows/ci.yml/badge.svg)](https://github.com/jeeleonard9-art/depcheckup/actions/workflows/ci.yml)
[![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B-blue)](https://github.com/jeeleonard9-art/depcheckup/blob/main/pyproject.toml)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](https://github.com/jeeleonard9-art/depcheckup/blob/main/LICENSE)

**A read-only checkup for the packages your coding agent installs.** It tells you, in plain
language, which dependencies the registry has never heard of, which were published days ago,
and which almost nobody downloads.

Coding agents invent package names. Attackers register those names with malware inside
("slopsquatting"), so the next agent that makes the same mistake installs their code.
depcheckup does not block anything and never installs anything — it reads your manifests and
your installed environment, asks the public registries three questions per package, and
explains what it found.

- Zero runtime dependencies (Python standard library only)
- npm and PyPI
- Reads `package.json`, `node_modules`, `requirements*.txt`, `pyproject.toml` (Python 3.11+,
  where `tomllib` is in the standard library), and the installed Python environment
- Fails open: anything it cannot verify is reported as *could not check*, never as dangerous
- Sends only package names in registry and download-count lookups — no code, no paths, no telemetry

## Install

Requires Python 3.9 or newer.

```bash
pip install depcheckup
depcheckup --no-installed
```

Run without installing into your project environment:

```bash
uvx depcheckup --no-installed    # or: pipx run depcheckup --no-installed
```

Without `--no-installed`, depcheckup also checks the packages installed in the Python
environment that runs it. When you use `uvx` or `pipx run`, that is the isolated tool
environment, so the commands above skip it. To check your own environment, install depcheckup
into it with pip.

To install from source:

```bash
pip install git+https://github.com/jeeleonard9-art/depcheckup.git
```

## What it looks like

A project with one invented package, one package almost nobody downloads, one local
dependency and two healthy ones:

```console
$ depcheckup --no-installed
depcheckup 0.1.0 - read-only dependency checkup
Root: .
Scanned: package.json, requirements.txt
Checked against: npm https://registry.npmjs.org, pypi https://pypi.org
Thresholds: first published less than 30 days ago = suspicious; fewer than 100 downloads last week = suspicious

DANGER - the registry does not have this package (1)
  fastapi-authkit-pro (pypi, requirements.txt)
    Why: https://pypi.org has no package named fastapi-authkit-pro. Either the name is misspelled, or an AI assistant invented it - that is how hallucinated packages get installed.
    What to do: Check the project's own documentation for the real name before installing. If your team uses a private registry this can be normal: depcheckup asked https://pypi.org.

SUSPICIOUS - worth a look before you install (1)
  react-codeshift (npm, package.json)
    Why: react-codeshift exists on https://registry.npmjs.org, but it had only 15 downloads in the last week, below the 100 threshold.
    What to do: Open the package page before you install it: check who publishes it, whether it links to a source repository, and whether the name is what you expected. If it is your own package or an internal one, you can ignore this.

SKIPPED - not a package from a public registry (1)
  my-internal-ui (npm, package.json)
    Why: my-internal-ui is not a package from a public registry (its version spec 'file:../internal-ui' points outside the public registry), so there is nothing to look up.
    What to do: Check it yourself: open the location it points at and confirm you trust it.

LOOKS FINE (2)
  left-pad (npm, package.json)
    Why: left-pad exists on https://registry.npmjs.org, was first published 4671 days ago and had 1986473 downloads in the last week.
    What to do: Nothing looked unusual. No action needed.
  requests (pypi, requirements.txt)
    Why: requests exists on https://pypi.org, was first published 5795 days ago and had 331601904 downloads in the last week.
    What to do: Nothing looked unusual. No action needed.

Summary: 1 danger, 1 suspicious, 1 skipped, 2 ok
Exit code: 1
```

That output is a real run, captured on 2026-12-27 against the public registries. Registry data
changes every day, so your numbers and verdicts will differ — and if `fastapi-authkit-pro` ever
gets published, that is exactly the attack this tool exists to catch.

## The three checks

| Check | Question | Verdict |
| --- | --- | --- |
| Hallucinated name | Does the registry have this package at all? | **danger** (HTTP 404) |
| Suspiciously new | Was it first published less than 30 days ago? | suspicious |
| Almost unused | Did it get fewer than 100 downloads last week? | suspicious |

Only an explicit `404` from the registry is *danger*. Both thresholds are configurable
(`--min-age-days`, `--min-weekly-downloads`).

## What it does not do

- It does not install, block, rewrite or delete anything. It is a report, not a gate.
- It does not scan package contents, look for CVEs, or judge whether code is malicious.
- It does not replace a lockfile audit or a real vulnerability scanner.
- It does not upload your project. It sends only package names: to the configured registry for
  package metadata, and to `api.npmjs.org` or `pypistats.org` for weekly download counts.
  Download-count lookups use those public services even when you configure a private registry.

## Exit codes

| Code | Meaning |
| --- | --- |
| `0` | No danger. Suspicious, unknown and skipped findings do not change this. |
| `1` | At least one package the registry explicitly does not have (HTTP 404). |
| `2` | Usage error or internal failure. |

## Options

```
depcheckup [PATH] [--json] [--offline] [--no-installed]
           [--min-age-days N] [--min-weekly-downloads N]
           [--jobs N] [--timeout SECONDS] [--version]
```

`PATH` is the project directory to check (default: the current directory).

| Option | Effect |
| --- | --- |
| `--json` | Print JSON instead of text, for agents and CI |
| `--offline` | Query no registry; packages that would be looked up are reported as *could not check*, and skipped packages remain skipped |
| `--no-installed` | Skip the installed Python environment (does not skip `node_modules`) |
| `--min-age-days N` | Flag packages first published fewer than N days ago (default 30) |
| `--min-weekly-downloads N` | Flag packages with fewer than N downloads last week (default 100) |
| `--jobs N` | Look up N packages at the same time (default 8) |
| `--timeout SECONDS` | Per-request timeout in seconds (default 10) |
| `--version` | Print the version and exit |
| `-h`, `--help` | Show help and exit |

Both thresholds must be zero or greater, `--jobs` must be at least 1, and `--timeout` must be
greater than zero.

```bash
depcheckup ./my-project --json
depcheckup --offline --no-installed
depcheckup --min-age-days 14 --min-weekly-downloads 500
```

## Failing open, on purpose

A checkup that cries wolf gets uninstalled. So:

- Timeouts, DNS failures, HTTP 5xx, rate limits, invalid JSON and unexpected response shapes all
  end as **could not check**, with the reason printed.
- Weekly download counts for PyPI come from a third-party service; when it is unavailable the
  download check is simply reported as unchecked.
- Packages installed from a local directory, a URL or a git repository (PEP 610 metadata) are
  **skipped**, not reported as missing from PyPI.
- On Python 3.9 and 3.10 there is no `tomllib`, so `pyproject.toml` is reported as **not
  checked** instead of being parsed. Every other source works on those versions.
- If you use a private registry, depcheckup asks it for package metadata
  (`npm_config_registry` or `NPM_CONFIG_REGISTRY`; `PIP_INDEX_URL`, falling back to
  `UV_INDEX_URL`), and package lookups name the source they used.

## Reproduce the example above

```bash
mkdir demo && cd demo
cat > package.json <<'EOF'
{
  "name": "demo-app",
  "dependencies": {
    "left-pad": "^1.3.0",
    "react-codeshift": "^1.0.0",
    "my-internal-ui": "file:../internal-ui"
  }
}
EOF
cat > requirements.txt <<'EOF'
requests==2.31.0
fastapi-authkit-pro==0.1.0
EOF
depcheckup --no-installed
```

## Development

```bash
pip install -e ".[dev]"
pytest            # 138 offline tests, no network access
ruff check .
```

The default test run is offline: every registry call goes through a fake transport, and the
fail-open branches are covered. Optional smoke tests against the real registries are deselected
by default and can be run with `pytest -m network`.

CI runs the offline suite on Linux and Windows with Python 3.9–3.13, and on macOS with Python
3.10–3.13 (Python 3.9 on Linux uses `ubuntu-24.04`).

See [CONTRIBUTING.md](https://github.com/jeeleonard9-art/depcheckup/blob/main/CONTRIBUTING.md) and [CHANGELOG.md](https://github.com/jeeleonard9-art/depcheckup/blob/main/CHANGELOG.md).

## License

MIT — see [LICENSE](https://github.com/jeeleonard9-art/depcheckup/blob/main/LICENSE).
