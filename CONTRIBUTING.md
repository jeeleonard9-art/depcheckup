# Contributing

Thanks for taking a look. depcheckup is deliberately small: standard library only, one job,
no blocking, no telemetry.

## Ground rules

1. **Read-only.** Nothing may install, modify, move or delete anything in the user's project or
   environment. Blocking is out of scope for v0.x.
2. **Fail open.** If a check cannot be verified, report it as *could not check* with the reason.
   Never upgrade an unverifiable result to danger. Only an explicit registry `404` is danger.
3. **No new runtime dependencies.** Dev dependencies are fine (`pytest`, `ruff`).
4. **Plain language.** Every finding says what was found, why it is flagged, and what to do.

## Development

```bash
pip install -e ".[dev]"
pytest                 # offline suite, never touches the network
pytest -m network      # optional smoke test against the real registries
ruff check .
```

The offline suite drives every registry call through a fake transport, including each fail-open
branch (timeouts, DNS failures, HTTP 5xx, rate limits, invalid JSON, unexpected response shapes,
missing download counts, missing release dates).

## Adding a check or an ecosystem

- Parsers live in `src/depcheckup/parsers.py`; they must never touch the network.
- Registry clients live in `src/depcheckup/registries.py`; they must never raise. Return
  `exists=None` plus an error string instead.
- Verdict rules live in `src/depcheckup/checks.py` as pure functions.
- Write the test first, then the implementation. New behaviour needs a test in the offline suite.

## Reporting a false positive

Please include the package name, the ecosystem, the registry you use, and the `--json` output
with any secrets removed. False positives are bugs.
