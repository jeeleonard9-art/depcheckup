"""Data structures shared by parsers, registry clients, checks and reports."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, List, Optional

ECOSYSTEM_NPM = "npm"
ECOSYSTEM_PYPI = "pypi"

# Verdict levels. Only `danger` influences the exit code.
LEVEL_DANGER = "danger"
LEVEL_SUSPICIOUS = "suspicious"
LEVEL_UNKNOWN = "unknown"
LEVEL_SKIPPED = "skipped"
LEVEL_OK = "ok"

LEVEL_ORDER: Dict[str, int] = {
    LEVEL_DANGER: 0,
    LEVEL_SUSPICIOUS: 1,
    LEVEL_UNKNOWN: 2,
    LEVEL_SKIPPED: 3,
    LEVEL_OK: 4,
}

CODE_NOT_FOUND = "not-found"
CODE_TOO_NEW = "too-new"
CODE_LOW_DOWNLOADS = "low-downloads"
CODE_UNKNOWN = "unknown"
CODE_SKIPPED = "skipped"


@dataclass(frozen=True)
class Requirement:
    """One dependency as written in a manifest or found in an environment."""

    name: str
    ecosystem: str
    source: str
    resolved: bool = True
    skip_reason: str = ""


@dataclass
class PackageFacts:
    """What a registry told us. `None` always means "we do not know"."""

    ecosystem: str
    name: str
    queried_name: str
    source: str
    exists: Optional[bool] = None
    first_release: Optional[datetime] = None
    weekly_downloads: Optional[int] = None
    errors: List[str] = field(default_factory=list)


@dataclass
class Finding:
    """A plain-language verdict for one requirement."""

    requirement: Requirement
    level: str
    code: str
    why: str
    advice: str
    checks: List[Dict[str, str]] = field(default_factory=list)
    age_days: Optional[int] = None
    weekly_downloads: Optional[int] = None
    registry_source: str = ""
