"""Read dependency manifests and installed environments.

Nothing here touches the network. Anything that cannot be understood is
reported as a note or as an unresolved requirement, never guessed at.
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, List, Optional, Tuple

from depcheckup.models import ECOSYSTEM_NPM, ECOSYSTEM_PYPI, Requirement

try:  # Python 3.11+
    import tomllib
except ImportError:  # pragma: no cover - Python 3.9 / 3.10
    tomllib = None  # type: ignore[assignment]


class SourceError(Exception):
    """A dependency file exists but could not be read."""


@dataclass
class ParsedSource:
    label: str
    requirements: List[Requirement] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)


_NPM_PART_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._~-]*$")
_PYPI_NAME_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)")
_NAME_AT_URL_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)\s*(\[[^\]]*\])?\s*@\s*(.+)$")

_NPM_NON_REGISTRY_PREFIXES = (
    "workspace:",
    "file:",
    "link:",
    "portal:",
    "npm:",
    "git+",
    "git:",
    "github:",
    "gitlab:",
    "bitbucket:",
    "http://",
    "https://",
)


def normalize_pypi_name(name: str) -> str:
    """PEP 503 normalisation: lowercase, runs of -_. collapse to a single -."""
    return re.sub(r"[-_.]+", "-", name).lower()


def is_valid_npm_name(name: Any) -> bool:
    if not isinstance(name, str) or not name or name != name.strip():
        return False
    if " " in name or ".." in name:
        return False
    if "/" in name:
        if not name.startswith("@"):
            return False
        parts = name.split("/")
        if len(parts) != 2:
            return False
        scope, package = parts[0][1:], parts[1]
        if not scope or not package:
            return False
        return bool(_NPM_PART_RE.match(scope) and _NPM_PART_RE.match(package))
    return bool(_NPM_PART_RE.match(name))


def is_valid_pypi_name(name: Any) -> bool:
    return bool(isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name))


def requirement_key(requirement: Requirement) -> Tuple[str, str, bool, str]:
    """Identity of a requirement, used to merge duplicates across sources."""
    name = (
        normalize_pypi_name(requirement.name)
        if requirement.ecosystem == ECOSYSTEM_PYPI
        else requirement.name
    )
    return (requirement.ecosystem, name, requirement.resolved, requirement.skip_reason)


# --- npm ---------------------------------------------------------------------


def _npm_spec_is_registry(spec: str) -> Tuple[bool, str]:
    lowered = spec.strip().lower()
    for prefix in _NPM_NON_REGISTRY_PREFIXES:
        if lowered.startswith(prefix):
            return False, f"its version spec {spec!r} points outside the public registry"
    return True, ""


def parse_package_json(path: Any) -> ParsedSource:
    path = Path(path)
    label = "package.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SourceError(f"{label} could not be read: {exc}") from exc
    if not isinstance(data, dict):
        raise SourceError(f"{label} is not a JSON object")

    parsed = ParsedSource(label)
    for section in ("dependencies", "devDependencies"):
        mapping = data.get(section)
        if mapping is None:
            continue
        if not isinstance(mapping, dict):
            parsed.notes.append(f"{label}: {section} is not an object, skipped")
            continue
        for name, spec in mapping.items():
            if not is_valid_npm_name(name):
                parsed.notes.append(
                    f"{label}: skipped {name!r} in {section}, not a valid npm package name"
                )
                continue
            if not isinstance(spec, str):
                parsed.notes.append(f"{label}: skipped {name}, its version is not a string")
                continue
            resolved, reason = _npm_spec_is_registry(spec)
            parsed.requirements.append(
                Requirement(
                    name=name,
                    ecosystem=ECOSYSTEM_NPM,
                    source=label,
                    resolved=resolved,
                    skip_reason=reason,
                )
            )
    return parsed


def scan_node_modules(path: Any) -> ParsedSource:
    path = Path(path)
    parsed = ParsedSource("node_modules")
    if not path.is_dir():
        return parsed
    for entry in sorted(path.iterdir()):
        if not entry.is_dir() or entry.name.startswith("."):
            continue
        if entry.name.startswith("@"):
            for sub in sorted(entry.iterdir()):
                if not sub.is_dir():
                    continue
                name = f"{entry.name}/{sub.name}"
                if is_valid_npm_name(name):
                    parsed.requirements.append(
                        Requirement(name=name, ecosystem=ECOSYSTEM_NPM, source="node_modules")
                    )
                else:
                    parsed.notes.append(
                        f"node_modules: skipped {name!r}, not a valid npm package name"
                    )
            continue
        if is_valid_npm_name(entry.name):
            parsed.requirements.append(
                Requirement(name=entry.name, ecosystem=ECOSYSTEM_NPM, source="node_modules")
            )
        else:
            parsed.notes.append(
                f"node_modules: skipped {entry.name!r}, not a valid npm package name"
            )
    return parsed


# --- PyPI: requirements.txt --------------------------------------------------


def _unresolved_name(value: str) -> Tuple[str, str]:
    text = value.strip()
    if "#egg=" in text:
        egg = text.split("#egg=", 1)[1].strip()
        if egg:
            return egg, "it is installed from a git or URL location, not from PyPI"
    if text.startswith((".", "/", "~")):
        return text, "it is a local path, not a package on PyPI"
    return text, "it is installed from a URL or version control, not from PyPI"


def _parse_requirement_line(line: str, label: str) -> Optional[Requirement]:
    match = _NAME_AT_URL_RE.match(line)
    if match:
        return Requirement(
            name=match.group(1),
            ecosystem=ECOSYSTEM_PYPI,
            source=label,
            resolved=False,
            skip_reason="it is installed from a URL, not from PyPI",
        )
    if "://" in line or line.startswith("git+"):
        name, reason = _unresolved_name(line)
        return Requirement(
            name=name, ecosystem=ECOSYSTEM_PYPI, source=label, resolved=False, skip_reason=reason
        )
    if line.startswith((".", "/", "~")):
        name, reason = _unresolved_name(line)
        return Requirement(
            name=name, ecosystem=ECOSYSTEM_PYPI, source=label, resolved=False, skip_reason=reason
        )
    match = _PYPI_NAME_RE.match(line)
    if not match:
        return None
    return Requirement(name=match.group(1), ecosystem=ECOSYSTEM_PYPI, source=label)


def _read_requirements(path: Path, parsed: ParsedSource, seen: set) -> None:
    try:
        resolved_path = path.resolve()
    except OSError:
        resolved_path = path
    if resolved_path in seen:
        parsed.notes.append(f"{parsed.label}: {path.name} was already read, skipped")
        return
    seen.add(resolved_path)

    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        parsed.notes.append(f"{parsed.label}: could not read {path.name} ({exc})")
        return

    joined = text.replace("\\\r\n", " ").replace("\\\n", " ")
    for raw_line in joined.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("-"):
            _handle_option_line(line, path, parsed, seen)
            continue
        requirement = _parse_requirement_line(line, parsed.label)
        if requirement is None:
            parsed.notes.append(f"{parsed.label}: could not understand {line!r}, skipped")
            continue
        parsed.requirements.append(requirement)


def _handle_option_line(line: str, current: Path, parsed: ParsedSource, seen: set) -> None:
    parts = line.split(None, 1)
    option = parts[0]
    value = parts[1].strip() if len(parts) > 1 else ""

    if option in ("-r", "--requirement"):
        if not value:
            parsed.notes.append(f"{parsed.label}: {option} without a file name, skipped")
            return
        _read_requirements(current.parent / value, parsed, seen)
        return

    if option in ("-c", "--constraint"):
        parsed.notes.append(
            f"{parsed.label}: constraints file {value or '(unnamed)'} was not checked"
        )
        return

    if option in ("-e", "--editable"):
        name, reason = _unresolved_name(value or line)
        parsed.requirements.append(
            Requirement(
                name=name,
                ecosystem=ECOSYSTEM_PYPI,
                source=parsed.label,
                resolved=False,
                skip_reason=reason,
            )
        )
        return

    if option in ("--index-url", "-i", "--extra-index-url", "--find-links", "-f"):
        parsed.notes.append(
            f"{parsed.label}: {option} {value} noted; depcheckup queries the registry "
            "configured in your environment"
        )
        return


def parse_requirements_txt(path: Any) -> ParsedSource:
    path = Path(path)
    parsed = ParsedSource(path.name)
    _read_requirements(path, parsed, set())
    return parsed


# --- PyPI: pyproject.toml ----------------------------------------------------


def _as_list(value: Any) -> List[Any]:
    return value if isinstance(value, list) else []


def _add_pep508(parsed: ParsedSource, spec: Any) -> None:
    if not isinstance(spec, str):
        parsed.notes.append(f"{parsed.label}: skipped a non-string dependency entry")
        return
    requirement = _parse_requirement_line(spec.strip(), parsed.label)
    if requirement is None:
        parsed.notes.append(f"{parsed.label}: could not understand {spec!r}, skipped")
        return
    parsed.requirements.append(requirement)


def _add_poetry_dependencies(parsed: ParsedSource, mapping: Any) -> None:
    if not isinstance(mapping, dict):
        return
    for name, value in mapping.items():
        if not isinstance(name, str) or name.lower() == "python":
            continue
        if not is_valid_pypi_name(name):
            parsed.notes.append(f"{parsed.label}: skipped {name!r}, not a valid PyPI package name")
            continue
        resolved, reason = True, ""
        if isinstance(value, dict):
            for key in ("git", "path", "url", "file"):
                if key in value:
                    resolved = False
                    reason = f"poetry installs it from a {key} location, not from PyPI"
                    break
        parsed.requirements.append(
            Requirement(
                name=name,
                ecosystem=ECOSYSTEM_PYPI,
                source=parsed.label,
                resolved=resolved,
                skip_reason=reason,
            )
        )


def parse_pyproject(path: Any) -> ParsedSource:
    path = Path(path)
    label = "pyproject.toml"
    if tomllib is None:  # Python 3.9 / 3.10
        raise SourceError(
            "this interpreter has no tomllib, which needs Python 3.11 or newer, "
            "so its dependencies were not checked"
        )
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SourceError(f"{label} could not be read: {exc}") from exc

    parsed = ParsedSource(label)
    project = data.get("project") if isinstance(data.get("project"), dict) else {}
    for spec in _as_list(project.get("dependencies")):
        _add_pep508(parsed, spec)
    optional = project.get("optional-dependencies")
    if isinstance(optional, dict):
        for specs in optional.values():
            for spec in _as_list(specs):
                _add_pep508(parsed, spec)

    tool = data.get("tool") if isinstance(data.get("tool"), dict) else {}
    poetry = tool.get("poetry") if isinstance(tool.get("poetry"), dict) else {}
    _add_poetry_dependencies(parsed, poetry.get("dependencies"))
    groups = poetry.get("group")
    if isinstance(groups, dict):
        for group in groups.values():
            if isinstance(group, dict):
                _add_poetry_dependencies(parsed, group.get("dependencies"))
    return parsed


# --- installed environment ---------------------------------------------------


def direct_url_reason(raw: str) -> str:
    """PEP 610 metadata: a non-empty reason means the package is not from PyPI."""
    if not raw:
        return ""
    try:
        data = json.loads(raw)
    except ValueError:
        return ""
    if not isinstance(data, dict):
        return ""
    if data.get("vcs_info"):
        return "it was installed from a version control URL, not from PyPI"
    if data.get("dir_info"):
        return "it was installed from a local directory, not from PyPI"
    if data.get("url"):
        return "it was installed from a direct URL, not from PyPI"
    return ""


def installed_python_packages() -> ParsedSource:
    label = f"installed packages ({sys.executable})"
    parsed = ParsedSource(label)
    try:
        from importlib import metadata

        distributions = list(metadata.distributions())
    except Exception as exc:  # pragma: no cover - depends on the environment
        parsed.notes.append(f"could not list installed packages: {exc}")
        return parsed

    seen = set()
    for dist in distributions:
        try:
            name = dist.metadata["Name"] if dist.metadata else None
        except Exception:  # pragma: no cover - broken metadata
            name = None
        if not isinstance(name, str) or not is_valid_pypi_name(name):
            continue
        key = normalize_pypi_name(name)
        if key in seen:
            continue
        seen.add(key)
        try:
            raw_direct_url = dist.read_text("direct_url.json") or ""
        except Exception:  # pragma: no cover - broken metadata
            raw_direct_url = ""
        reason = direct_url_reason(raw_direct_url)
        parsed.requirements.append(
            Requirement(
                name=name,
                ecosystem=ECOSYSTEM_PYPI,
                source=label,
                resolved=not reason,
                skip_reason=reason,
            )
        )
    return parsed
