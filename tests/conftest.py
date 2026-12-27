"""Shared test helpers.

Every test in this suite is offline: registries are driven by FakeTransport,
which returns canned HTTP responses or raises canned transport errors.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from depcheckup.registries import Response, TransportError  # noqa: E402

# Fixed clock so age checks are deterministic.
NOW = datetime(2026, 12, 27, 12, 0, 0, tzinfo=timezone.utc)

NPM_BASE = "https://registry.npmjs.org"
NPM_DL = "https://api.npmjs.org/downloads/point/last-week"
PYPI_BASE = "https://pypi.org"
PYPI_STATS = "https://pypistats.org/api/packages"


class FakeTransport:
    """Maps URL -> Response, or an exception instance to raise."""

    def __init__(self, routes: dict, default=None):
        self.routes = routes
        self.default = default
        self.calls: list[str] = []

    def get(self, url: str, timeout: float) -> Response:
        self.calls.append(url)
        if url in self.routes:
            value = self.routes[url]
        elif self.default is not None:
            value = self.default
        else:
            raise AssertionError(f"unexpected URL requested: {url}")
        if isinstance(value, Exception):
            raise value
        return value


def npm_packument(name: str, created: str = "2015-03-01T00:00:00.000Z") -> Response:
    return Response(
        200,
        json.dumps(
            {
                "name": name,
                "time": {
                    "created": created,
                    "modified": "2026-01-01T00:00:00.000Z",
                    "1.0.0": created,
                },
            }
        ),
    )


def npm_downloads(count: int) -> Response:
    return Response(200, json.dumps({"downloads": count, "package": "x"}))


def pypi_json(name: str, upload: str = "2015-03-01T00:00:00.000000Z") -> Response:
    return Response(
        200,
        json.dumps(
            {
                "info": {"name": name},
                "releases": {"1.0.0": [{"upload_time_iso_8601": upload}]},
            }
        ),
    )


def pypi_stats(count: int) -> Response:
    return Response(
        200,
        json.dumps({"data": {"last_day": count, "last_week": count, "last_month": count}}),
    )


def healthy_npm_routes(name: str) -> dict:
    return {f"{NPM_BASE}/{name}": npm_packument(name), f"{NPM_DL}/{name}": npm_downloads(5000)}


def healthy_pypi_routes(name: str) -> dict:
    return {
        f"{PYPI_BASE}/pypi/{name}/json": pypi_json(name),
        f"{PYPI_STATS}/{name}/recent": pypi_stats(5000),
    }


@pytest.fixture
def now() -> datetime:
    return NOW


__all__ = [
    "NOW",
    "NPM_BASE",
    "NPM_DL",
    "PYPI_BASE",
    "PYPI_STATS",
    "FakeTransport",
    "Response",
    "TransportError",
    "healthy_npm_routes",
    "healthy_pypi_routes",
    "npm_downloads",
    "npm_packument",
    "pypi_json",
    "pypi_stats",
]
