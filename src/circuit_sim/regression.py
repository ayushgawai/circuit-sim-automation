"""Regression harness: runs simulations, collects results, flags untested cases."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from .tb_generator import CircuitSpec, Port, TestbenchGenerator
from .waveform import VCDParser, WaveformAnalyzer
from .coverage import CoverageAnalyzer, CoverageReport, Requirement


@dataclass
class TestCase:
    """A single test case in the regression suite."""
    name: str
    description: str
    circuit_spec: CircuitSpec
    stimulus_vectors: List[Dict[str, int]] = field(default_factory=list)
    expected_outputs: Optional[Dict[str, List[int]]] = None
    tags: List[str] = field(default_factory=list)


@dataclass
class TestResult:
    """Result of running a single test case."""
    test_name: str
    passed: bool
    simulation_time_ms: float = 0.0
    stdout: str = ""
    stderr: str = ""
    vcd_path: Optional[str] = None
    coverage_data: Optional[Dict[str, Any]] = None
    error_message: str = ""


class RegressionHarness:
    """CI-like regression test harness for Verilog simulations."""

    def __init__(self, work_dir: str | Path = "sim_work"):
        self.work_dir = Path(work_dir)
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self.tests: List[TestCase] = []
        self.results: List[TestResult] = []
        self.iverilog_path: Optional[str] = None
        self.vvp_path: Optional[str] = None
        self._detect_tools()

    def _detect_tools(self) -> None:
        self.iverilog_path = shutil.which("iverilog")
        self.vvp_path = shutil.which("vvp")

    def has_iverilog(self) -> bool:
        return self.iverilog_path is not None

    def add_test(self, test: TestCase) -> None:
        self.tests.append(test)

    def _generate_custom_stimulus(self, test: TestCase, tb_path: Path) -> Path:
        """Generate a testbench with custom stimulus vectors."""
        tb_gen = TestbenchGenerator(test.circuit_spec)
        tb_content = tb_gen.generate()

        stim_override = "  // Custom stimulus vectors\n"
        stim_override += "  initial begin\n"
        stim_override += f"    $display(\"%t | {test.name}: starting custom stimulus\", $time);\n"

        for i, vec in enumerate(test.stimulus_vectors):
            stim_override += f"    // Vector {i}\n"
            for sig, val in vec.items():
                stim_override += f"    {sig} = {val}'b{val:0{sig.count('[') + 1 if '[' in sig else 1}b};\n"
            stim_override += "    @(posedge clk); #(1);\n"

        stim_override += "    $display(\"%t | Custom stimulus complete\", $time);\n"
        stim_override += "    $finish;\n"
        stim_override += "  end\n"

        tb_content = tb_content.replace(
            "  // Apply stimulus vectors\n    $display",
            stim_override + "    $display"
        )

        tb_path.write_text(tb_content)
        return tb_path

    def run_test(self, test: TestCase) -> TestResult:
        """Run a single test case through Icarus Verilog."""
        start = time.time()
        result = TestResult(test_name=test.name, passed=False)
        test_dir = self.work_dir / test.name.replace(" ", "_").lower()
        test_dir.mkdir(exist_ok=True)

        if not self.has_iverilog():
            result.error_message = "iverilog not found. Install Icarus Verilog."
            result.simulation_time_ms = (time.time() - start) * 1000
            return result

        tb_path = test_dir / f"tb_{test.circuit_spec.module_name}.v"
        self._generate_custom_stimulus(test, tb_path)

        dut_path = test_dir / f"{test.circuit_spec.module_name}.v"
        if not dut_path.exists():
            dut_content = self._generate_default_dut(test.circuit_spec)
            dut_path.write_text(dut_content)

        sim_out = test_dir / "sim.out"
        try:
            compile = subprocess.run(
                [self.iverilog_path, "-g2012", "-o", str(sim_out),
                 str(dut_path), str(tb_path)],
                capture_output=True, text=True, timeout=30,
                cwd=str(test_dir),
            )
            if compile.returncode != 0:
                result.error_message = f"Compile error: {compile.stderr[:500]}"
                result.stderr = compile.stderr
                result.simulation_time_ms = (time.time() - start) * 1000
                return result

            run = subprocess.run(
                [self.vvp_path, str(sim_out)],
                capture_output=True, text=True, timeout=30,
                cwd=str(test_dir),
            )
            result.stdout = run.stdout
            result.stderr = run.stderr

            vcd_file = test_dir / f"tb_{test.circuit_spec.module_name}.vcd"
            if vcd_file.exists():
                result.vcd_path = str(vcd_file)
                analyzer = WaveformAnalyzer(vcd_file)
                result.coverage_data = analyzer.analyze()

            result.passed = run.returncode == 0 and "error" not in run.stderr.lower()

        except subprocess.TimeoutExpired:
            result.error_message = "Simulation timed out (30s limit)"
        except Exception as e:
            result.error_message = str(e)

        result.simulation_time_ms = (time.time() - start) * 1000
        return result

    def _generate_default_dut(self, spec: CircuitSpec) -> str:
        """Generate a minimal default DUT for testing."""
        ports = []
        for p in spec.ports:
            w = f"[{p.width - 1}:0] " if p.width > 1 else ""
            ports.append(f"  {p.direction} {w}{p.name}")

        ports_str = ",\n".join(ports)

        # Determine module type for a sensible default
        inputs = [p for p in spec.ports if p.direction == "input"]
        outputs = [p for p in spec.ports if p.direction == "output"]

        behavior = ""
        if len(inputs) == 2 and len(outputs) == 2 and spec.module_name.lower().startswith("half"):
            a, b = inputs[0].name, inputs[1].name
            s, c = outputs[0].name, outputs[1].name
            behavior = f"  assign {s} = {a} ^ {b};\n  assign {c} = {a} & {b};\n"
        elif len(inputs) >= 2 and len(outputs) >= 1:
            in_names = " & ".join(p.name for p in inputs)
            behavior = f"  assign {outputs[0].name} = {in_names};\n"
            for out in outputs[1:]:
                behavior += f"  assign {out.name} = {inputs[0].name};\n"
        else:
            for out in outputs:
                behavior += f"  assign {out.name} = {inputs[0].name if inputs else \"1'b0\"};\n"

        return f"""\
`default_nettype none
module {spec.module_name};
{ports_str}
);
{behavior}
endmodule
`default_nettype wire
"""

    def run_all(self, progress_callback=None) -> List[TestResult]:
        """Run all registered tests."""
        self.results = []
        for i, test in enumerate(self.tests):
            if progress_callback:
                progress_callback(f"Running {test.name} ({i + 1}/{len(self.tests)})")
            result = self.run_test(test)
            self.results.append(result)
        return self.results

    def analyze_coverage(self) -> CoverageReport:
        """Analyze coverage across all test results."""
        analyzer = CoverageAnalyzer()
        analyzer.load_requirements(self._default_requirements())

        for result in self.results:
            if result.coverage_data:
                analyzer.set_vcd_data(result.coverage_data)
            analyzer.set_parsed_output(result.stdout)

        return analyzer.analyze()

    def _default_requirements(self) -> List[Dict[str, Any]]:
        return [
            {
                "id": "REQ-01",
                "description": "Module compiles without errors",
                "category": "functional",
                "priority": "critical",
                "conditions": ["simulation complete"],
            },
            {
                "id": "REQ-02",
                "description": "Output produces expected values for basic inputs",
                "category": "functional",
                "priority": "high",
                "conditions": ["expected", "pass", "correct"],
            },
            {
                "id": "REQ-03",
                "description": "All-zero input vector is tested",
                "category": "corner",
                "priority": "medium",
                "signals": [],
                "conditions": ["all_zeros"],
            },
            {
                "id": "REQ-04",
                "description": "All-ones input vector is tested",
                "category": "corner",
                "priority": "medium",
                "signals": [],
                "conditions": ["all_ones"],
            },
            {
                "id": "REQ-05",
                "description": "Timing meets requirements (no violations)",
                "category": "timing",
                "priority": "high",
                "conditions": ["setup_violation", "hold_violation", "max_delay"],
            },
            {
                "id": "REQ-06",
                "description": "VCD waveform file is generated",
                "category": "functional",
                "priority": "low",
                "conditions": [".vcd"],
            },
        ]

    def generate_report(self) -> str:
        """Generate a complete regression report."""
        lines = []
        lines.append("=" * 72)
        lines.append("REGRESSION TEST REPORT")
        lines.append(f"Generated: {datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S UTC')}")
        lines.append(f"circuit-sim-automation v0.1.0")
        lines.append("=" * 72)

        passed = sum(1 for r in self.results if r.passed)
        failed = len(self.results) - passed
        lines.append(f"\nTests: {len(self.results)} total, {passed} passed, {failed} failed")
        lines.append("")

        lines.append("-" * 72)
        lines.append("TEST RESULTS")
        lines.append("-" * 72)
        for r in self.results:
            status = "PASS" if r.passed else "FAIL"
            marker = "+" if r.passed else "x"
            lines.append(f"  [{marker}] {r.test_name:<30s} {status} ({r.simulation_time_ms:.1f}ms)")
            if r.error_message:
                lines.append(f"      Error: {r.error_message[:100]}")

        coverage = self.analyze_coverage()
        lines.append("")
        lines.append("-" * 72)
        lines.append("COVERAGE ANALYSIS")
        lines.append("-" * 72)
        lines.append(f"  Requirements covered: {coverage.covered_count}/{coverage.total}")
        lines.append(f"  Coverage: {coverage.coverage_pct:.1f}%")
        for cat, stats in coverage.by_category().items():
            pct = stats["covered"] / stats["total"] * 100 if stats["total"] > 0 else 0
            lines.append(f"    {cat}: {stats['covered']}/{stats['total']} ({pct:.1f}%)")

        lines.append("")
        lines.append("=" * 72)

        # Flag untested corner cases
        uncovered = coverage.uncovered
        if uncovered:
            lines.append("UNTESTED CORNER CASES")
            lines.append("-" * 72)
            for r in uncovered:
                lines.append(f"  ! [{r.requirement.id}] {r.requirement.description}")
                lines.append(f"    Priority: {r.requirement.priority}")
            lines.append("")

        lines.append("=" * 72)
        return "\n".join(lines)

    def export_results(self, path: str | Path) -> None:
        """Export results as JSON."""
        data = {
            "timestamp": datetime.utcnow().isoformat(),
            "tools": {
                "iverilog": self.iverilog_path,
                "vvp": self.vvp_path,
            },
            "tests": [
                {
                    "name": r.test_name,
                    "passed": r.passed,
                    "time_ms": r.simulation_time_ms,
                    "error": r.error_message,
                    "vcd": r.vcd_path,
                }
                for r in self.results
            ],
            "coverage": self.analyze_coverage().to_dict(),
        }
        Path(path).write_text(json.dumps(data, indent=2))

    def flag_corner_cases(self) -> List[Dict[str, Any]]:
        """Identify untested corner cases from failed/partial results."""
        flags = []
        for r in self.results:
            if not r.passed:
                flags.append({
                    "test": r.test_name,
                    "issue": r.error_message,
                    "severity": "high",
                    "recommendation": "Add stimulus vectors for untested input combinations",
                })
            if r.coverage_data and r.coverage_data.get("timing", {}).get("max_delay_ns", 0) > 15:
                flags.append({
                    "test": r.test_name,
                    "issue": f"Max delay {r.coverage_data['timing']['max_delay_ns']}ns exceeds 15ns threshold",
                    "severity": "medium",
                    "recommendation": "Review timing constraints",
                })

        coverage = self.analyze_coverage()
        for ur in coverage.uncovered:
            if ur.requirement.priority in ("high", "critical"):
                flags.append({
                    "test": "coverage",
                    "issue": f"Uncovered requirement: {ur.requirement.id}",
                    "description": ur.requirement.description,
                    "severity": "high" if ur.requirement.priority == "critical" else "medium",
                    "recommendation": f"Add test vectors to cover: {ur.requirement.description}",
                })

        return flags
