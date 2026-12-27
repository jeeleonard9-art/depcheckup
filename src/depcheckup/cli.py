"""Command line entry point.

Exit codes are fixed:
  0 = no danger
  1 = at least one package the registry explicitly does not have (HTTP 404)
  2 = usage error or internal failure
Unknown and skipped findings never change the exit code.
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Optional

from depcheckup import __version__
from depcheckup.checks import Thresholds
from depcheckup.checkup import run_checkup
from depcheckup.registries import (
    DEFAULT_NPM_BASE,
    DEFAULT_PYPI_BASE,
    DEFAULT_TIMEOUT,
    NpmRegistry,
    PyPIRegistry,
)
from depcheckup.report import render_json, render_text


def _npm_base_from_env() -> str:
    raw = os.environ.get("npm_config_registry") or os.environ.get("NPM_CONFIG_REGISTRY") or ""
    return raw.rstrip("/") or DEFAULT_NPM_BASE


def _pypi_base_from_env() -> str:
    raw = os.environ.get("PIP_INDEX_URL") or os.environ.get("UV_INDEX_URL") or ""
    trimmed = raw.rstrip("/")
    if trimmed.endswith("/simple"):
        trimmed = trimmed[: -len("/simple")]
    return trimmed or DEFAULT_PYPI_BASE


def build_registries(timeout: float = DEFAULT_TIMEOUT, offline: bool = False) -> Dict[str, object]:
    if offline:
        return {}
    return {
        "npm": NpmRegistry(base_url=_npm_base_from_env(), timeout=timeout),
        "pypi": PyPIRegistry(base_url=_pypi_base_from_env(), timeout=timeout),
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="depcheckup",
        description=(
            "Read-only checkup of the packages your coding agent added or wants to add. "
            "Reports, in plain language, which packages the registry does not have, "
            "which are suspiciously new, and which almost nobody downloads. "
            "It never installs, blocks or changes anything."
        ),
    )
    parser.add_argument("path", nargs="?", default=".", help="project directory (default: .)")
    parser.add_argument("--json", action="store_true", help="print JSON instead of text")
    parser.add_argument(
        "--offline",
        action="store_true",
        help="query no registry; every package is reported as unchecked",
    )
    parser.add_argument(
        "--no-installed",
        action="store_true",
        help="skip the installed Python environment",
    )
    parser.add_argument(
        "--min-age-days",
        type=int,
        default=30,
        help="a package first published fewer days ago is suspicious (default: 30)",
    )
    parser.add_argument(
        "--min-weekly-downloads",
        type=int,
        default=100,
        help="a package with fewer downloads last week is suspicious (default: 100)",
    )
    parser.add_argument(
        "--jobs",
        type=int,
        default=8,
        help="how many packages to look up at the same time (default: 8)",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT,
        help=f"per-request timeout in seconds (default: {DEFAULT_TIMEOUT:g})",
    )
    parser.add_argument("--version", action="store_true", help="print the version and exit")
    return parser


def main(
    argv=None,
    *,
    registries: Optional[Dict[str, object]] = None,
    now: Optional[datetime] = None,
    stdout=None,
    stderr=None,
) -> int:
    stdout = stdout if stdout is not None else sys.stdout
    stderr = stderr if stderr is not None else sys.stderr

    parser = _build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:  # argparse already printed the message
        code = exc.code
        if code is None:
            return 0
        return code if isinstance(code, int) else 2

    if args.version:
        stdout.write(f"depcheckup {__version__}\n")
        return 0

    root = Path(args.path)
    if not root.is_dir():
        stderr.write(f"depcheckup: {args.path} is not a directory\n")
        return 2
    if args.min_age_days < 0 or args.min_weekly_downloads < 0:
        stderr.write("depcheckup: thresholds must not be negative\n")
        return 2
    if args.timeout <= 0:
        stderr.write("depcheckup: --timeout must be greater than zero\n")
        return 2
    if args.jobs < 1:
        stderr.write("depcheckup: --jobs must be at least 1\n")
        return 2

    thresholds = Thresholds(
        min_age_days=args.min_age_days,
        min_weekly_downloads=args.min_weekly_downloads,
    )

    try:
        active_registries = (
            registries
            if registries is not None
            else build_registries(timeout=args.timeout, offline=args.offline)
        )
        checkup = run_checkup(
            root,
            registries=active_registries,
            thresholds=thresholds,
            now=now or datetime.now(timezone.utc),
            include_installed=not args.no_installed,
            jobs=args.jobs,
        )
        output = render_json(checkup) if args.json else render_text(checkup)
        stdout.write(output if output.endswith("\n") else output + "\n")
    except Exception as exc:  # never crash with a traceback on the user's terminal
        stderr.write(f"depcheckup: unexpected failure: {exc}\n")
        return 2

    return checkup.exit_code


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
