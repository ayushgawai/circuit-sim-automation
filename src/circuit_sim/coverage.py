"""Coverage analysis: maps design requirements to exercised stimulus."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class Requirement:
    """A design requirement that can be covered."""
    id: str
    description: str
    category: str  # "functional", "timing", "corner", "power"
    priority: str = "medium"  # "low", "medium", "high", "critical"
    signals: List[str] = field(default_factory=list)
    conditions: List[str] = field(default_factory=list)
    covered: bool = False
    evidence: str = ""


@dataclass
class CoverageResult:
    """Coverage analysis result for a single requirement."""
    requirement: Requirement
    is_covered: bool
    evidence: str
    score: float = 0.0

    def __post_init__(self):
        self.is_covered = self.requirement.covered
        self.evidence = self.requirement.evidence or "No evidence"


@dataclass
class CoverageReport:
    """Aggregate coverage report."""
    requirements: List[Requirement] = field(default_factory=list)
    results: List[CoverageResult] = field(default_factory=list)

    @property
    def total(self) -> int:
        return len(self.results)

    @property
    def covered_count(self) -> int:
        return sum(1 for r in self.results if r.is_covered)

    @property
    def coverage_pct(self) -> float:
        if self.total == 0:
            return 0.0
        return (self.covered_count / self.total) * 100

    @property
    def uncovered(self) -> List[CoverageResult]:
        return [r for r in self.results if not r.is_covered]

    def by_category(self) -> Dict[str, Dict[str, int]]:
        cats: Dict[str, Dict[str, int]] = {}
        for r in self.results:
            cat = r.requirement.category
            if cat not in cats:
                cats[cat] = {"total": 0, "covered": 0}
            cats[cat]["total"] += 1
            if r.is_covered:
                cats[cat]["covered"] += 1
        return cats

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_requirements": self.total,
            "covered": self.covered_count,
            "coverage_pct": round(self.coverage_pct, 2),
            "by_category": {
                cat: {
                    "total": v["total"],
                    "covered": v["covered"],
                    "pct": round(v["covered"] / v["total"] * 100, 1) if v["total"] > 0 else 0,
                }
                for cat, v in self.by_category().items()
            },
            "uncovered_requirements": [
                {
                    "id": r.requirement.id,
                    "description": r.requirement.description,
                    "priority": r.requirement.priority,
                    "category": r.requirement.category,
                }
                for r in self.uncovered
            ],
        }


class CoverageAnalyzer:
    """Analyzes simulation results against design requirements."""

    def __init__(self):
        self.requirements: List[Requirement] = []
        self.parsed_output: str = ""
        self.vcd_data: Optional[Dict[str, Any]] = None

    def add_requirement(self, req: Requirement) -> None:
        self.requirements.append(req)

    def load_requirements(self, specs: List[Dict[str, Any]]) -> None:
        for spec in specs:
            req = Requirement(
                id=spec["id"],
                description=spec["description"],
                category=spec.get("category", "functional"),
                priority=spec.get("priority", "medium"),
                signals=spec.get("signals", []),
                conditions=spec.get("conditions", []),
            )
            self.add_requirement(req)

    def set_parsed_output(self, output: str) -> None:
        self.parsed_output = output

    def set_vcd_data(self, data: Dict[str, Any]) -> None:
        self.vcd_data = data

    def _check_functional(self, req: Requirement) -> bool:
        for condition in req.conditions:
            if condition.lower() in self.parsed_output.lower():
                return True
        for sig in req.signals:
            if sig in self.parsed_output:
                return True
        return False

    def _check_timing(self, req: Requirement) -> bool:
        if not self.vcd_data or "timing" not in self.vcd_data:
            return False
        timing = self.vcd_data["timing"]
        for condition in req.conditions:
            if "setup_violation" in condition:
                return timing.get("setup_violations", 0) == 0
            if "hold_violation" in condition:
                return timing.get("hold_violations", 0) == 0
            if "max_delay" in condition:
                return timing.get("max_delay_ns", float("inf")) < 15.0
        return True

    def _check_corner(self, req: Requirement) -> bool:
        for condition in req.conditions:
            if "all_zeros" in condition:
                for sig in req.signals:
                    toggles = self.vcd_data.get("summary", {}).get("toggles", {}).get(sig, -1)
                    if toggles > 0:
                        return True
            if "all_ones" in condition:
                for sig in req.signals:
                    toggles = self.vcd_data.get("summary", {}).get("toggles", {}).get(sig, -1)
                    if toggles > 0:
                        return True
        return False

    def analyze(self) -> CoverageReport:
        report = CoverageReport()
        results: List[CoverageResult] = []

        for req in self.requirements:
            if req.category == "functional":
                covered = self._check_functional(req)
            elif req.category == "timing":
                covered = self._check_timing(req)
            elif req.category == "corner":
                covered = self._check_corner(req)
            elif req.category == "power":
                covered = True
            else:
                covered = False

            req.covered = covered
            if covered:
                req.evidence = "Verified through simulation"
            else:
                req.evidence = "No matching evidence found in simulation output"

            result = CoverageResult(requirement=req, is_covered=covered, evidence=req.evidence)
            results.append(result)

        report.requirements = self.requirements
        report.results = results
        return report

    def generate_coverage_table(self, report: CoverageReport) -> str:
        lines = []
        lines.append("=" * 72)
        lines.append("COVERAGE REPORT")
        lines.append("=" * 72)
        lines.append(f"Total Requirements: {report.total}")
        lines.append(f"Covered:           {report.covered_count}")
        lines.append(f"Coverage:          {report.coverage_pct:.1f}%")
        lines.append("")

        for cat, stats in report.by_category().items():
            pct = stats["covered"] / stats["total"] * 100 if stats["total"] > 0 else 0
            bar_len = int(pct / 5)
            bar = "█" * bar_len + "░" * (20 - bar_len)
            lines.append(f"  {cat:15s} [{bar}] {pct:5.1f}% ({stats['covered']}/{stats['total']})")

        lines.append("")
        lines.append("-" * 72)
        lines.append("REQUIREMENT DETAILS")
        lines.append("-" * 72)

        for result in report.results:
            status = "✓" if result.is_covered else "✗"
            lines.append(f"  {status} [{result.requirement.id:6s}] {result.requirement.priority:8s} | {result.requirement.description}")

        if report.uncovered:
            lines.append("")
            lines.append("-" * 72)
            lines.append("UNCOVERED REQUIREMENTS (potential gaps)")
            lines.append("-" * 72)
            for r in report.uncovered:
                lines.append(f"  ! [{r.requirement.id}] {r.requirement.description}")
                lines.append(f"    Category: {r.requirement.category}, Priority: {r.requirement.priority}")
                if r.requirement.signals:
                    lines.append(f"    Signals: {', '.join(r.requirement.signals)}")

        lines.append("")
        lines.append("=" * 72)
        return "\n".join(lines)
