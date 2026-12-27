# depcheckup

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
- Reads `package.json`, `node_modules`, `requirements.txt`, `pyproject.toml` (Python 3.11+,
  where `tomllib` is in the standard library), and the installed Python environment
- Fails open: anything it cannot verify is reported as *could not check*, never as dangerous
- Sends nothing but package names to the registries — no code, no paths, no telemetry

## Install

```bash
pipx run depcheckup          # or: uvx depcheckup
```

> Status: v0.1.0 is not on PyPI yet. Until it is published, install from a clone:
> `pip install .`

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
- It does not upload your project. The only thing that leaves your machine is the package name
  in a request to the registry you already use.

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

| Option | Effect |
| --- | --- |
| `--json` | Machine-readable output for agents and CI |
| `--offline` | Query no registry; everything is reported as *could not check* |
| `--no-installed` | Skip the installed Python environment |
| `--jobs N` | Look up N packages at the same time (default 8) |
| `--timeout` | Per-request timeout in seconds (default 10) |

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
- If you use a private registry, depcheckup asks it (`npm_config_registry`, `PIP_INDEX_URL`,
  `UV_INDEX_URL`), and every verdict names the source it used.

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

Every registry call in the test suite goes through a fake transport, so the suite never touches
the network and covers each fail-open branch.

## License

MIT — see [LICENSE](LICENSE).
