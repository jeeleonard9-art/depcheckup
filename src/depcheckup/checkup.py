"""Run a whole checkup: discover sources, look packages up, build findings."""

from __future__ import annotations

import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

from depcheckup.checks import Thresholds, evaluate, exit_code
from depcheckup.models import LEVEL_ORDER, Finding, Requirement
from depcheckup.parsers import (
    ParsedSource,
    SourceError,
    installed_python_packages,
    parse_package_json,
    parse_pyproject,
    parse_requirements_txt,
    requirement_key,
    scan_node_modules,
)


@dataclass
class Checkup:
    root: str
    findings: List[Finding]
    notes: List[str]
    scanned: List[str]
    registry_sources: Dict[str, str]
    thresholds: Thresholds
    interpreter: Optional[str]
    offline: bool

    @property
    def exit_code(self) -> int:
        return exit_code(self.findings)


def _merge_duplicates(requirements: List[Requirement]) -> List[Requirement]:
    merged: Dict[tuple, Requirement] = {}
    order: List[tuple] = []
    for requirement in requirements:
        key = requirement_key(requirement)
        if key not in merged:
            merged[key] = requirement
            order.append(key)
            continue
        existing = merged[key]
        if requirement.source not in existing.source.split(", "):
            merged[key] = replace(existing, source=f"{existing.source}, {requirement.source}")
    return [merged[key] for key in order]


def _safe_facts(registry, name: str, notes: List[str]):
    """A registry client must never take the whole run down."""
    try:
        return registry.facts(name)
    except Exception as exc:  # pragma: no cover - defensive
        notes.append(f"lookup of {name} failed unexpectedly: {exc}")
        return None


def run_checkup(
    root,
    registries: Dict[str, object],
    thresholds: Thresholds,
    now: datetime,
    include_installed: bool = True,
    jobs: int = 1,
) -> Checkup:
    root_path = Path(root)
    notes: List[str] = []
    scanned: List[str] = []
    collected: List[Requirement] = []
    file_sources_found = False

    def add(parsed: ParsedSource) -> None:
        scanned.append(parsed.label)
        collected.extend(parsed.requirements)
        notes.extend(parsed.notes)

    def try_add(path: Path, parser) -> None:
        nonlocal file_sources_found
        if not path.exists():
            return
        file_sources_found = True
        try:
            add(parser(path))
        except SourceError as exc:
            notes.append(f"could not read {path.name}: {exc}")

    try_add(root_path / "package.json", parse_package_json)
    try_add(root_path / "node_modules", scan_node_modules)
    try_add(root_path / "pyproject.toml", parse_pyproject)
    for path in sorted(root_path.glob("requirements*.txt")):
        try_add(path, parse_requirements_txt)

    interpreter = None
    if include_installed:
        add(installed_python_packages())
        interpreter = sys.executable

    if not file_sources_found:
        notes.append(f"no dependency files found in {root_path}")

    offline = not registries
    if offline:
        notes.append("offline mode: no registry was queried, so nothing was verified")

    requirements = _merge_duplicates(collected)
    lookups = [
        (index, requirement)
        for index, requirement in enumerate(requirements)
        if requirement.resolved and requirement.ecosystem in registries
    ]

    facts_by_index: Dict[int, object] = {}
    workers = max(1, int(jobs))
    if lookups and workers > 1 and len(lookups) > 1:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {
                pool.submit(
                    _safe_facts, registries[requirement.ecosystem], requirement.name, notes
                ): index
                for index, requirement in lookups
            }
            for future, index in futures.items():
                facts_by_index[index] = future.result()
    else:
        for index, requirement in lookups:
            facts_by_index[index] = _safe_facts(
                registries[requirement.ecosystem], requirement.name, notes
            )

    findings: List[Finding] = []
    for index, requirement in enumerate(requirements):
        findings.append(evaluate(requirement, facts_by_index.get(index), thresholds, now))

    findings.sort(key=lambda f: (LEVEL_ORDER.get(f.level, 99), f.requirement.name.lower()))

    registry_sources = {
        ecosystem: getattr(registry, "base_url", "") for ecosystem, registry in registries.items()
    }
    return Checkup(
        root=str(root_path),
        findings=findings,
        notes=notes,
        scanned=scanned,
        registry_sources=registry_sources,
        thresholds=thresholds,
        interpreter=interpreter,
        offline=offline,
    )
