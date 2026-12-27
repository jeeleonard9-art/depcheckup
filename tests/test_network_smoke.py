"""Optional smoke test against the real registries.

Deselected by default (`addopts = -m "not network"`). Run it with:

    pytest -m network
"""

from __future__ import annotations

import uuid

import pytest

from depcheckup.registries import NpmRegistry, PyPIRegistry

pytestmark = pytest.mark.network


def test_npm_lookup_of_a_well_known_package():
    facts = NpmRegistry(timeout=20).facts("left-pad")

    assert facts.exists is True
    assert facts.first_release is not None
    assert facts.weekly_downloads is not None


def test_npm_lookup_of_an_invented_name_is_not_found():
    name = f"depcheckup-smoke-{uuid.uuid4().hex[:12]}"

    facts = NpmRegistry(timeout=20).facts(name)

    assert facts.exists is False


def test_pypi_lookup_of_a_well_known_package():
    facts = PyPIRegistry(timeout=20).facts("requests")

    assert facts.exists is True
    assert facts.first_release is not None


def test_pypi_lookup_of_an_invented_name_is_not_found():
    name = f"depcheckup-smoke-{uuid.uuid4().hex[:12]}"

    facts = PyPIRegistry(timeout=20).facts(name)

    assert facts.exists is False
