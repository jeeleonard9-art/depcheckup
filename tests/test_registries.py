"""Registry clients driven by a fake transport.

The clients must never raise: any failure becomes `exists=None` plus an error
string, so the caller can fail open.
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
    pypi_stats,
)
from depcheckup.registries import NpmRegistry, PyPIRegistry

EXPECTED_OLD = datetime(2015, 3, 1, tzinfo=timezone.utc)


# --- npm ---------------------------------------------------------------------


def test_npm_healthy_package():
    transport = FakeTransport(
        {
            f"{NPM_BASE}/left-pad": npm_packument("left-pad"),
            f"{NPM_DL}/left-pad": npm_downloads(5000),
        }
    )

    facts = NpmRegistry(transport=transport).facts("left-pad")

    assert facts.exists is True
    assert facts.first_release == EXPECTED_OLD
    assert facts.weekly_downloads == 5000
    assert facts.errors == []
    assert facts.source == NPM_BASE


def test_npm_404_means_not_found():
    transport = FakeTransport({f"{NPM_BASE}/ghostpkg": Response(404, "not found")})

    facts = NpmRegistry(transport=transport).facts("ghostpkg")

    assert facts.exists is False
    assert facts.first_release is None
    assert facts.weekly_downloads is None
    assert transport.calls == [f"{NPM_BASE}/ghostpkg"]


def test_npm_scoped_name_is_queried_as_is():
    transport = FakeTransport(
        {
            f"{NPM_BASE}/@scope/pkg": npm_packument("@scope/pkg"),
            f"{NPM_DL}/@scope/pkg": npm_downloads(10),
        }
    )

    facts = NpmRegistry(transport=transport).facts("@scope/pkg")

    assert facts.exists is True
    assert facts.weekly_downloads == 10


def test_npm_falls_back_to_earliest_version_time():
    body = json.dumps(
        {
            "name": "x",
            "time": {
                "modified": "2026-01-01T00:00:00.000Z",
                "1.0.0": "2018-01-01T00:00:00.000Z",
                "0.9.0": "2016-06-01T00:00:00.000Z",
            },
        }
    )
    transport = FakeTransport(
        {f"{NPM_BASE}/x": Response(200, body), f"{NPM_DL}/x": npm_downloads(1)}
    )

    facts = NpmRegistry(transport=transport).facts("x")

    assert facts.first_release == datetime(2016, 6, 1, tzinfo=timezone.utc)


def test_npm_server_error_is_unknown():
    transport = FakeTransport({f"{NPM_BASE}/x": Response(500, "boom")})

    facts = NpmRegistry(transport=transport).facts("x")

    assert facts.exists is None
    assert any("500" in e for e in facts.errors)


def test_npm_invalid_json_is_unknown():
    transport = FakeTransport({f"{NPM_BASE}/x": Response(200, "<html>nope</html>")})

    facts = NpmRegistry(transport=transport).facts("x")

    assert facts.exists is None
    assert any("json" in e.lower() for e in facts.errors)


def test_npm_unexpected_shape_is_unknown():
    transport = FakeTransport({f"{NPM_BASE}/x": Response(200, json.dumps({"foo": 1}))})

    facts = NpmRegistry(transport=transport).facts("x")

    assert facts.exists is None
    assert facts.errors


def test_npm_transport_error_is_unknown():
    transport = FakeTransport({f"{NPM_BASE}/x": TransportError("timed out")})

    facts = NpmRegistry(transport=transport).facts("x")

    assert facts.exists is None
    assert any("timed out" in e for e in facts.errors)


def test_npm_downloads_failure_keeps_existence():
    transport = FakeTransport(
        {f"{NPM_BASE}/x": npm_packument("x"), f"{NPM_DL}/x": Response(503, "down")}
    )

    facts = NpmRegistry(transport=transport).facts("x")

    assert facts.exists is True
    assert facts.weekly_downloads is None
    assert any("download" in e.lower() for e in facts.errors)


def test_npm_unparsable_created_time_is_reported():
    body = json.dumps({"name": "x", "time": {"created": "not-a-date"}})
    transport = FakeTransport(
        {f"{NPM_BASE}/x": Response(200, body), f"{NPM_DL}/x": npm_downloads(5)}
    )

    facts = NpmRegistry(transport=transport).facts("x")

    assert facts.exists is True
    assert facts.first_release is None
    assert any("date" in e.lower() or "time" in e.lower() for e in facts.errors)


def test_npm_custom_base_url_is_recorded_as_source():
    base = "https://npm.internal.example"
    transport = FakeTransport(
        {f"{base}/x": npm_packument("x"), f"{NPM_DL}/x": npm_downloads(5)}
    )

    facts = NpmRegistry(transport=transport, base_url=base).facts("x")

    assert facts.source == base
    assert facts.exists is True


def test_npm_timeout_is_passed_to_transport():
    seen = {}

    class RecordingTransport:
        def get(self, url, timeout):
            seen["timeout"] = timeout
            return Response(404, "")

    NpmRegistry(transport=RecordingTransport(), timeout=3.5).facts("x")

    assert seen["timeout"] == 3.5


# --- PyPI --------------------------------------------------------------------


def test_pypi_healthy_package():
    transport = FakeTransport(
        {
            f"{PYPI_BASE}/pypi/requests/json": pypi_json("requests"),
            f"{PYPI_STATS}/requests/recent": pypi_stats(9000),
        }
    )

    facts = PyPIRegistry(transport=transport).facts("requests")

    assert facts.exists is True
    assert facts.first_release == EXPECTED_OLD
    assert facts.weekly_downloads == 9000
    assert facts.errors == []


def test_pypi_404_means_not_found():
    transport = FakeTransport({f"{PYPI_BASE}/pypi/ghostpkg/json": Response(404, "")})

    facts = PyPIRegistry(transport=transport).facts("ghostpkg")

    assert facts.exists is False


def test_pypi_name_is_normalised_before_lookup():
    transport = FakeTransport(
        {
            f"{PYPI_BASE}/pypi/zope-interface/json": pypi_json("zope.interface"),
            f"{PYPI_STATS}/zope-interface/recent": pypi_stats(100),
        }
    )

    facts = PyPIRegistry(transport=transport).facts("zope.interface")

    assert facts.queried_name == "zope-interface"
    assert facts.exists is True


def test_pypi_uses_earliest_release_upload_time():
    body = json.dumps(
        {
            "info": {"name": "x"},
            "releases": {
                "2.0.0": [{"upload_time_iso_8601": "2020-01-01T00:00:00.000000Z"}],
                "1.0.0": [{"upload_time_iso_8601": "2014-05-05T00:00:00.000000Z"}],
            },
        }
    )
    transport = FakeTransport(
        {f"{PYPI_BASE}/pypi/x/json": Response(200, body), f"{PYPI_STATS}/x/recent": pypi_stats(5)}
    )

    facts = PyPIRegistry(transport=transport).facts("x")

    assert facts.first_release == datetime(2014, 5, 5, tzinfo=timezone.utc)


def test_pypi_empty_releases_is_reported_as_missing_date():
    body = json.dumps({"info": {"name": "x"}, "releases": {}})
    transport = FakeTransport(
        {f"{PYPI_BASE}/pypi/x/json": Response(200, body), f"{PYPI_STATS}/x/recent": pypi_stats(5)}
    )

    facts = PyPIRegistry(transport=transport).facts("x")

    assert facts.exists is True
    assert facts.first_release is None
    assert facts.errors


def test_pypi_stats_failure_keeps_existence():
    transport = FakeTransport(
        {
            f"{PYPI_BASE}/pypi/x/json": pypi_json("x"),
            f"{PYPI_STATS}/x/recent": TransportError("connection reset"),
        }
    )

    facts = PyPIRegistry(transport=transport).facts("x")

    assert facts.exists is True
    assert facts.weekly_downloads is None
    assert any("download" in e.lower() for e in facts.errors)


def test_pypi_unexpected_shape_is_unknown():
    transport = FakeTransport(
        {f"{PYPI_BASE}/pypi/x/json": Response(200, json.dumps({"info": {"name": "x"}}))}
    )

    facts = PyPIRegistry(transport=transport).facts("x")

    assert facts.exists is None
    assert facts.errors


def test_pypi_transport_error_is_unknown():
    transport = FakeTransport(
        {f"{PYPI_BASE}/pypi/x/json": TransportError("name resolution failed")}
    )

    facts = PyPIRegistry(transport=transport).facts("x")

    assert facts.exists is None
    assert any("name resolution failed" in e for e in facts.errors)


@pytest.mark.parametrize("status", [429, 500, 502, 503])
def test_pypi_rate_limit_and_server_errors_are_unknown(status):
    transport = FakeTransport({f"{PYPI_BASE}/pypi/x/json": Response(status, "nope")})

    facts = PyPIRegistry(transport=transport).facts("x")

    assert facts.exists is None
    assert any(str(status) in e for e in facts.errors)
