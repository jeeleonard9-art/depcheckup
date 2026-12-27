"""Registry clients.

Design rules:
  * A client never raises. Anything it cannot verify becomes `exists=None`
    plus an error string, so the caller can fail open.
  * Only an explicit HTTP 404 counts as "the registry does not have this".
  * A 200 response must look like the document we expect; anything else is
    treated as unknown rather than guessed at.
"""

from __future__ import annotations

import json
import socket
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Optional, Tuple

from depcheckup import __version__
from depcheckup.models import ECOSYSTEM_NPM, ECOSYSTEM_PYPI, PackageFacts
from depcheckup.parsers import normalize_pypi_name

DEFAULT_NPM_BASE = "https://registry.npmjs.org"
DEFAULT_NPM_DOWNLOADS = "https://api.npmjs.org/downloads/point/last-week"
DEFAULT_PYPI_BASE = "https://pypi.org"
DEFAULT_PYPI_STATS = "https://pypistats.org/api/packages"
DEFAULT_TIMEOUT = 10.0

USER_AGENT = f"depcheckup/{__version__} (+https://github.com/depcheckup/depcheckup)"


@dataclass(frozen=True)
class Response:
    status: int
    body: str


class TransportError(Exception):
    """The request never produced an HTTP response."""


class UrllibTransport:
    """Real HTTP transport. Network problems become TransportError."""

    def get(self, url: str, timeout: float) -> Response:
        request = urllib.request.Request(
            url, headers={"Accept": "application/json", "User-Agent": USER_AGENT}
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                body = response.read().decode("utf-8", "replace")
                return Response(response.status, body)
        except urllib.error.HTTPError as exc:  # a real response, keep the status
            body = exc.read().decode("utf-8", "replace") if exc.fp else ""
            return Response(exc.code, body)
        except (urllib.error.URLError, socket.timeout, TimeoutError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            raise TransportError(str(reason)) from exc


def _parse_time(value: Any) -> Optional[datetime]:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _fetch_json(
    transport: Any, url: str, timeout: float, errors: list, what: str
) -> Tuple[str, Any]:
    """Return ("ok", payload) | ("not-found", None) | ("unknown", None)."""
    try:
        response = transport.get(url, timeout)
    except TransportError as exc:
        errors.append(f"network error while fetching {what}: {exc}")
        return "unknown", None
    if response.status == 404:
        return "not-found", None
    if response.status != 200:
        errors.append(f"registry answered HTTP {response.status} for {what}")
        return "unknown", None
    try:
        return "ok", json.loads(response.body)
    except ValueError:
        errors.append(f"registry returned invalid JSON for {what}")
        return "unknown", None


class NpmRegistry:
    ecosystem = ECOSYSTEM_NPM

    def __init__(
        self,
        transport: Any = None,
        base_url: str = DEFAULT_NPM_BASE,
        downloads_url: str = DEFAULT_NPM_DOWNLOADS,
        timeout: float = DEFAULT_TIMEOUT,
    ):
        self.transport = transport or UrllibTransport()
        self.base_url = base_url.rstrip("/")
        self.downloads_url = downloads_url.rstrip("/")
        self.timeout = timeout

    def facts(self, name: str) -> PackageFacts:
        errors: list = []
        url = f"{self.base_url}/{name}"
        status, payload = _fetch_json(self.transport, url, self.timeout, errors, f"package {name}")

        if status == "not-found":
            return PackageFacts(
                self.ecosystem, name, name, self.base_url, exists=False, errors=errors
            )
        if status != "ok":
            return PackageFacts(
                self.ecosystem, name, name, self.base_url, exists=None, errors=errors
            )
        if not isinstance(payload, dict) or not any(
            key in payload for key in ("name", "versions", "time")
        ):
            errors.append(f"registry returned an unexpected document for package {name}")
            return PackageFacts(
                self.ecosystem, name, name, self.base_url, exists=None, errors=errors
            )

        first_release, time_error = self._first_release(payload.get("time"))
        if time_error:
            errors.append(time_error)
        weekly = self._weekly_downloads(name, errors)
        return PackageFacts(
            self.ecosystem,
            name,
            name,
            self.base_url,
            exists=True,
            first_release=first_release,
            weekly_downloads=weekly,
            errors=errors,
        )

    @staticmethod
    def _first_release(times: Any) -> Tuple[Optional[datetime], str]:
        if not isinstance(times, dict):
            return None, "the registry did not report any release dates"
        created = times.get("created")
        if isinstance(created, str):
            parsed = _parse_time(created)
            if parsed is None:
                return None, "could not parse the package creation date"
            return parsed, ""
        candidates = [
            parsed
            for key, value in times.items()
            if key not in ("created", "modified")
            for parsed in [_parse_time(value)]
            if parsed is not None
        ]
        if not candidates:
            return None, "could not parse any release date"
        return min(candidates), ""

    def _weekly_downloads(self, name: str, errors: list) -> Optional[int]:
        url = f"{self.downloads_url}/{name}"
        try:
            response = self.transport.get(url, self.timeout)
        except TransportError as exc:
            errors.append(f"network error while fetching download counts: {exc}")
            return None
        if response.status != 200:
            errors.append(f"download counts unavailable (HTTP {response.status})")
            return None
        try:
            payload = json.loads(response.body)
        except ValueError:
            errors.append("download counts response was not valid JSON")
            return None
        count = payload.get("downloads") if isinstance(payload, dict) else None
        if isinstance(count, bool) or not isinstance(count, int):
            errors.append("download counts response contained no download number")
            return None
        return count


class PyPIRegistry:
    ecosystem = ECOSYSTEM_PYPI

    def __init__(
        self,
        transport: Any = None,
        base_url: str = DEFAULT_PYPI_BASE,
        stats_url: str = DEFAULT_PYPI_STATS,
        timeout: float = DEFAULT_TIMEOUT,
    ):
        self.transport = transport or UrllibTransport()
        self.base_url = base_url.rstrip("/")
        self.stats_url = stats_url.rstrip("/")
        self.timeout = timeout

    def facts(self, name: str) -> PackageFacts:
        errors: list = []
        queried = normalize_pypi_name(name)
        url = f"{self.base_url}/pypi/{queried}/json"
        status, payload = _fetch_json(self.transport, url, self.timeout, errors, f"package {name}")

        if status == "not-found":
            return PackageFacts(
                self.ecosystem, name, queried, self.base_url, exists=False, errors=errors
            )
        if status != "ok":
            return PackageFacts(
                self.ecosystem, name, queried, self.base_url, exists=None, errors=errors
            )
        if not isinstance(payload, dict) or "info" not in payload or "releases" not in payload:
            errors.append(f"registry returned an unexpected document for package {name}")
            return PackageFacts(
                self.ecosystem, name, queried, self.base_url, exists=None, errors=errors
            )

        first_release, release_error = self._first_release(payload.get("releases"))
        if release_error:
            errors.append(release_error)
        weekly = self._weekly_downloads(queried, errors)
        return PackageFacts(
            self.ecosystem,
            name,
            queried,
            self.base_url,
            exists=True,
            first_release=first_release,
            weekly_downloads=weekly,
            errors=errors,
        )

    @staticmethod
    def _first_release(releases: Any) -> Tuple[Optional[datetime], str]:
        if not isinstance(releases, dict):
            return None, "the registry did not report any releases"
        dates = []
        for files in releases.values():
            if not isinstance(files, list):
                continue
            for entry in files:
                if not isinstance(entry, dict):
                    continue
                parsed = _parse_time(
                    entry.get("upload_time_iso_8601") or entry.get("upload_time")
                )
                if parsed is not None:
                    dates.append(parsed)
        if not dates:
            return None, "the registry reported no release dates"
        return min(dates), ""

    def _weekly_downloads(self, queried: str, errors: list) -> Optional[int]:
        url = f"{self.stats_url}/{queried}/recent"
        try:
            response = self.transport.get(url, self.timeout)
        except TransportError as exc:
            errors.append(f"network error while fetching download counts: {exc}")
            return None
        if response.status != 200:
            errors.append(f"download counts unavailable (HTTP {response.status})")
            return None
        try:
            payload = json.loads(response.body)
        except ValueError:
            errors.append("download counts response was not valid JSON")
            return None
        data = payload.get("data") if isinstance(payload, dict) else None
        count = data.get("last_week") if isinstance(data, dict) else None
        if isinstance(count, bool) or not isinstance(count, int):
            errors.append("download counts response contained no weekly download number")
            return None
        return count
