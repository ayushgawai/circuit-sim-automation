"""Unit tests for circuit-sim-automation."""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from circuit_sim.tb_generator import CircuitSpec, Port, TestbenchGenerator
from circuit_sim.waveform import VCDParser, WaveformAnalyzer, PowerEstimate, TimingMetrics
from circuit_sim.coverage import CoverageAnalyzer, CoverageReport, Requirement, CoverageResult
from circuit_sim.regression import RegressionHarness, TestCase


# ---------------------------------------------------------------------------
# Testbench Generator Tests
# ---------------------------------------------------------------------------

class TestPort:
    def test_port_creation(self):
        p = Port(name="clk", direction="input", width=1)
        assert p.name == "clk"
        assert p.direction == "input"

    def test_wide_port(self):
        p = Port(name="data", direction="output", width=8)
        assert p.width == 8


class TestCircuitSpec:
    def test_basic_spec(self):
        spec = CircuitSpec(module_name="and_gate")
        assert spec.module_name == "and_gate"
        assert spec.ports == []

    def test_with_ports(self):
        spec = CircuitSpec(
            module_name="adder",
            ports=[
                Port(name="a", direction="input", width=8),
                Port(name="b", direction="input", width=8),
                Port(name="sum", direction="output", width=8),
            ],
            clock_port="clk",
        )
        assert len(spec.ports) == 3
        assert spec.clock_port == "clk"


class TestTestbenchGenerator:
    @pytest.fixture
    def simple_spec(self):
        return CircuitSpec(
            module_name="half_adder",
            ports=[
                Port(name="a", direction="input", width=1),
                Port(name="b", direction="input", width=1),
                Port(name="sum", direction="output", width=1),
                Port(name="cout", direction="output", width=1),
            ],
            description="Half adder module",
            clock_port="clk",
        )

    def test_generates_verilog(self, simple_spec):
        gen = TestbenchGenerator(simple_spec)
        code = gen.generate()
        assert "`timescale" in code
        assert "tb_half_adder" in code
        assert "module half_adder" in code
        assert "dut" in code

    def test_contains_module_instantiation(self, simple_spec):
        gen = TestbenchGenerator(simple_spec)
        code = gen.generate()
        assert "half_adder dut" in code

    def test_contains_clock_gen(self, simple_spec):
        gen = TestbenchGenerator(simple_spec)
        code = gen.generate()
        assert "clk" in code
        assert "forever" in code

    def test_contains_vcd_dump(self, simple_spec):
        gen = TestbenchGenerator(simple_spec)
        code = gen.generate()
        assert "$dumpfile" in code
        assert "$dumpvars" in code

    def test_contains_monitor(self, simple_spec):
        gen = TestbenchGenerator(simple_spec)
        code = gen.generate()
        assert "$display" in code

    def test_contains_stimulus(self, simple_spec):
        gen = TestbenchGenerator(simple_spec)
        code = gen.generate()
        assert "Stimulus" in code or "stimulus" in code
        assert "$finish" in code

    def test_wide_port_declaration(self):
        spec = CircuitSpec(
            module_name="wide",
            ports=[Port(name="data_in", direction="input", width=16)],
            clock_port="clk",
        )
        gen = TestbenchGenerator(spec)
        code = gen.generate()
        assert "reg  [15:0] data_in" in code or "[15:0]" in code

    def test_write_creates_file(self, simple_spec):
        gen = TestbenchGenerator(simple_spec)
        with tempfile.TemporaryDirectory() as tmpdir:
            out = Path(tmpdir) / "tb.v"
            result = gen.write(out)
            assert result.exists()
            content = result.read_text()
            assert "tb_half_adder" in content


# ---------------------------------------------------------------------------
# Waveform Parser Tests
# ---------------------------------------------------------------------------

class TestVCDParser:
    def test_empty_vcd(self):
        parser = VCDParser("nonexistent.vcd")
        assert parser.signals == {}
        assert parser.end_time == 0

    def test_parse_minimal_vcd(self):
        with tempfile.NamedTemporaryFile(mode="w", suffix=".vcd", delete=False) as f:
            f.write("$version CircuitSim v0.1.0 $end\n")
            f.write("$timescale 1ns $end\n")
            f.write("$scope module dut $end\n")
            f.write("$var wire 1 ! clk $end\n")
            f.write("$var wire 1 \" out $end\n")
            f.write("$upscope $end\n")
            f.write("$enddefinitions $end\n")
            f.write("#0\n")
            f.write("0!\n")
            f.write("1\"\n")
            f.write("#1000\n")
            f.write("1!\n")
            f.write("0\"\n")
            f.write("#2000\n")
            f.write("0!\n")
            fpath = f.name

        try:
            parser = VCDParser(fpath)
            assert parser.end_time == 2000
            assert len(parser.signals) == 2
            assert "dut.clk" in parser.signals
            assert "dut.out" in parser.signals
        finally:
            os.unlink(fpath)

    def test_toggle_count(self):
        with tempfile.NamedTemporaryFile(mode="w", suffix=".vcd", delete=False) as f:
            f.write("$timescale 1ns $end\n")
            f.write("$scope module top $end\n")
            f.write("$var wire 1 # sig $end\n")
            f.write("$upscope $end\n")
            f.write("$enddefinitions $end\n")
            f.write("#0\n0#\n#10\n1#\n#20\n0#\n#30\n1#\n")
            fpath = f.name

        try:
            parser = VCDParser(fpath)
            toggles = parser.get_toggle_count("top.sig")
            assert toggles == 3
        finally:
            os.unlink(fpath)

    def test_no_toggle_count(self):
        with tempfile.NamedTemporaryFile(mode="w", suffix=".vcd", delete=False) as f:
            f.write("$timescale 1ns $end\n")
            f.write("$scope module top $end\n")
            f.write("$var wire 1 # sig $end\n")
            f.write("$upscope $end\n")
            f.write("$enddefinitions $end\n")
            f.write("#0\n0#\n")
            fpath = f.name

        try:
            parser = VCDParser(fpath)
            toggles = parser.get_toggle_count("top.sig")
            assert toggles == 0
        finally:
            os.unlink(fpath)

    def test_summary(self):
        with tempfile.NamedTemporaryFile(mode="w", suffix=".vcd", delete=False) as f:
            f.write("$timescale 1ns $end\n")
            f.write("$scope module m $end\n")
            f.write("$var wire 1 $ a $end\n")
            f.write("$upscope $end\n")
            f.write("$enddefinitions $end\n")
            f.write("#1000\n1$\n")
            fpath = f.name

        try:
            parser = VCDParser(fpath)
            summary = parser.summary()
            assert summary["end_time_ps"] == 1000
            assert summary["signal_count"] == 1
            assert "m.a" in summary["signals"]
        finally:
            os.unlink(fpath)


class TestTimingMetrics:
    def test_default_values(self):
        tm = TimingMetrics()
        assert tm.clock_period_ns == 10.0
        assert tm.max_delay_ns == 0.0
        assert tm.setup_violations == 0


class TestPowerEstimate:
    def test_toggle_rate(self):
        pe = PowerEstimate(signal="clk", toggle_count=100, total_samples=1000)
        assert pe.toggle_rate == 0.1

    def test_energy_calculation(self):
        pe = PowerEstimate(signal="clk", toggle_count=50, total_samples=1000)
        expected = 50 * 1.0 * 1.8 ** 2
        assert abs(pe.estimated_energy_pj - expected) < 0.01


class TestWaveformAnalyzer:
    def test_analyze_empty_vcd(self):
        with tempfile.NamedTemporaryFile(suffix=".vcd", delete=False) as f:
            f.write("")
            fpath = f.name

        try:
            analyzer = WaveformAnalyzer(fpath)
            result = analyzer.analyze()
            assert "timing" in result
            assert "power" in result
            assert "summary" in result
        finally:
            os.unlink(fpath)


# ---------------------------------------------------------------------------
# Coverage Tests
# ---------------------------------------------------------------------------

class TestRequirement:
    def test_creation(self):
        req = Requirement(
            id="R1", description="Test", category="functional", priority="high",
        )
        assert req.id == "R1"
        assert not req.covered

    def test_with_signals(self):
        req = Requirement(
            id="R2", description="Test signals", category="functional",
            signals=["clk", "data"],
        )
        assert "clk" in req.signals


class TestCoverageResult:
    def test_covered_result(self):
        req = Requirement(id="R1", description="Test", category="functional")
        req.covered = True
        req.evidence = "Found in simulation"
        result = CoverageResult(requirement=req, is_covered=True, evidence=req.evidence)
        assert result.is_covered

    def test_uncovered_result(self):
        req = Requirement(id="R2", description="Missing", category="functional")
        req.covered = False
        result = CoverageResult(requirement=req, is_covered=False, evidence="")
        assert not result.is_covered


class TestCoverageReport:
    def test_empty_report(self):
        report = CoverageReport()
        assert report.total == 0
        assert report.coverage_pct == 0.0

    def test_full_coverage(self):
        reqs = [
            Requirement(id=f"R{i}", description=f"Req {i}", category="functional")
            for i in range(4)
        ]
        for r in reqs:
            r.covered = True
        results = [CoverageResult(req, True, "OK") for req in reqs]
        report = CoverageReport(requirements=reqs, results=results)
        assert report.coverage_pct == 100.0

    def test_partial_coverage(self):
        reqs = [
            Requirement(id="R1", description="A", category="functional"),
            Requirement(id="R2", description="B", category="functional"),
        ]
        reqs[0].covered = True
        reqs[1].covered = False
        results = [CoverageResult(req, req.covered, "") for req in reqs]
        report = CoverageReport(requirements=reqs, results=results)
        assert report.coverage_pct == 50.0

    def test_uncovered_list(self):
        reqs = [
            Requirement(id="R1", description="A", category="functional"),
            Requirement(id="R2", description="B", category="functional"),
        ]
        reqs[0].covered = True
        reqs[1].covered = False
        results = [CoverageResult(req, req.covered, "") for req in reqs]
        report = CoverageReport(requirements=reqs, results=results)
        assert len(report.uncovered) == 1
        assert report.uncovered[0].requirement.id == "R2"

    def test_by_category(self):
        reqs = [
            Requirement(id="F1", description="F1", category="functional"),
            Requirement(id="F2", description="F2", category="functional"),
            Requirement(id="T1", description="T1", category="timing"),
        ]
        reqs[0].covered = True
        reqs[1].covered = True
        reqs[2].covered = False
        results = [CoverageResult(req, req.covered, "") for req in reqs]
        report = CoverageReport(requirements=reqs, results=results)
        cats = report.by_category()
        assert cats["functional"]["total"] == 2
        assert cats["functional"]["covered"] == 2
        assert cats["timing"]["total"] == 1
        assert cats["timing"]["covered"] == 0

    def test_to_dict(self):
        reqs = [
            Requirement(id="R1", description="Test", category="functional", priority="high"),
        ]
        reqs[0].covered = True
        results = [CoverageResult(reqs[0], True, "OK")]
        report = CoverageReport(requirements=reqs, results=results)
        d = report.to_dict()
        assert d["coverage_pct"] == 100.0
        assert d["total_requirements"] == 1


class TestCoverageAnalyzer:
    def test_default_requirements(self):
        analyzer = CoverageAnalyzer()
        reqs = analyzer._default_requirements()
        assert len(reqs) >= 4

    def test_load_requirements(self):
        analyzer = CoverageAnalyzer()
        specs = [
            {"id": "X1", "description": "Test X", "category": "functional"},
        ]
        analyzer.load_requirements(specs)
        assert len(analyzer.requirements) == 1

    def test_analyze_functional(self):
        analyzer = CoverageAnalyzer()
        req = Requirement(
            id="F1", description="Must pass", category="functional",
            conditions=["simulation complete"],
        )
        analyzer.add_requirement(req)
        analyzer.set_parsed_output("Simulation complete at time 1000")
        report = analyzer.analyze()
        assert report.coverage_pct == 100.0

    def test_analyze_uncovered(self):
        analyzer = CoverageAnalyzer()
        req = Requirement(
            id="F1", description="Must pass", category="functional",
            conditions=["not_present"],
        )
        analyzer.add_requirement(req)
        analyzer.set_parsed_output("Some other output")
        report = analyzer.analyze()
        assert report.coverage_pct == 0.0

    def test_analyze_timing(self):
        analyzer = CoverageAnalyzer()
        req = Requirement(
            id="T1", description="Timing check", category="timing",
            conditions=["setup_violation"],
        )
        analyzer.add_requirement(req)
        analyzer.set_vcd_data({
            "timing": {"setup_violations": 0, "hold_violations": 0},
        })
        report = analyzer.analyze()
        assert report.results[0].is_covered

    def test_generate_coverage_table(self):
        analyzer = CoverageAnalyzer()
        req = Requirement(id="R1", description="Test", category="functional")
        analyzer.add_requirement(req)
        analyzer.set_parsed_output("Simulation complete")
        report = analyzer.analyze()
        table = analyzer.generate_coverage_table(report)
        assert "COVERAGE REPORT" in table
        assert "R1" in table


# ---------------------------------------------------------------------------
# Regression Harness Tests
# ---------------------------------------------------------------------------

class TestTestCase:
    def test_creation(self):
        spec = CircuitSpec(module_name="dut", ports=[])
        test = TestCase(
            name="basic_test",
            description="Basic test",
            circuit_spec=spec,
        )
        assert test.name == "basic_test"
        assert not test.stimulus_vectors


class TestRegressionHarness:
    @pytest.fixture
    def harness(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            yield RegressionHarness(tmpdir)

    def test_initialization(self, harness):
        assert len(harness.tests) == 0
        assert harness.work_dir.exists()

    def test_add_test(self, harness):
        spec = CircuitSpec(module_name="dut", ports=[])
        test = TestCase(name="t1", description="Test 1", circuit_spec=spec)
        harness.add_test(test)
        assert len(harness.tests) == 1

    def test_builtin_tests(self):
        harness = RegressionHarness()
        harness._add_builtin_tests()
        assert len(harness.tests) >= 1
        names = [t.name for t in harness.tests]
        assert "half_adder_basic" in names

    def test_run_without_iverilog(self, harness):
        spec = CircuitSpec(module_name="dut", ports=[])
        test = TestCase(name="no_tool_test", description="No iverilog", circuit_spec=spec)
        harness.add_test(test)
        result = harness.run_test(test)
        assert not result.passed
        assert "iverilog" in result.error_message

    def test_run_all(self, harness):
        harness._add_builtin_tests()
        results = harness.run_all()
        assert len(results) == len(harness.tests)

    def test_flag_corner_cases_no_iverilog(self, harness):
        spec = CircuitSpec(module_name="dut", ports=[])
        test = TestCase(name="test", description="Test", circuit_spec=spec)
        harness.add_test(test)
        harness.run_all()
        flags = harness.flag_corner_cases()
        assert len(flags) >= 1
        assert flags[0]["severity"] == "high"

    def test_export_results(self, harness):
        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
            fpath = f.name
        try:
            harness.export_results(fpath)
            assert Path(fpath).exists()
            with open(fpath) as fh:
                data = json.load(fh)
            assert "tests" in data
            assert "coverage" in data
        finally:
            if os.path.exists(fpath):
                os.unlink(fpath)

    def test_generate_report(self, harness):
        spec = CircuitSpec(module_name="dut", ports=[])
        test = TestCase(name="rpt_test", description="Report test", circuit_spec=spec)
        harness.add_test(test)
        harness.run_all()
        report = harness.generate_report()
        assert "REGRESSION TEST REPORT" in report
        assert "rpt_test" in report


# ---------------------------------------------------------------------------
# Integration-style Tests
# ---------------------------------------------------------------------------

class TestEndToEnd:
    def test_generate_and_parse_vcd(self):
        spec = CircuitSpec(
            module_name="half_adder",
            ports=[
                Port(name="a", direction="input", width=1),
                Port(name="b", direction="input", width=1),
                Port(name="sum", direction="output", width=1),
                Port(name="cout", direction="output", width=1),
            ],
        )
        gen = TestbenchGenerator(spec)
        code = gen.generate()

        assert "tb_half_adder" in code
        assert "`timescale" in code
        assert "$dumpfile" in code
        assert "$finish" in code

    def test_vcd_parsing_full_pipeline(self):
        vcd_content = (
            "$version Test $end\n"
            "$timescale 1ns $end\n"
            "$scope module top $end\n"
            "$var wire 1 # clk $end\n"
            "$var wire 1 $ data $end\n"
            "$var wire 1 % q $end\n"
            "$upscope $end\n"
            "$enddefinitions $end\n"
            "#0\n0#\n0$\n0%\n"
            "#1000\n1#\n0$\n0%\n"
            "#2000\n1#\n1$\n0%\n"
            "#3000\n0#\n1$\n1%\n"
        )
        with tempfile.NamedTemporaryFile(mode="w", suffix=".vcd", delete=False) as f:
            f.write(vcd_content)
            fpath = f.name

        try:
            parser = VCDParser(fpath)
            assert parser.end_time == 3000
            assert parser.get_toggle_count("top.clk") == 2
            assert parser.get_toggle_count("top.data") == 1
            assert parser.get_toggle_count("top.q") == 1
        finally:
            os.unlink(fpath)

    def test_coverage_full_pipeline(self):
        analyzer = CoverageAnalyzer()
        analyzer.load_requirements([
            {"id": "R1", "description": "Sim runs", "category": "functional",
             "conditions": ["simulation complete"]},
            {"id": "R2", "description": "Timing OK", "category": "timing",
             "conditions": ["setup_violation"]},
        ])
        analyzer.set_parsed_output("Simulation complete")
        analyzer.set_vcd_data({"timing": {"setup_violations": 0}})

        report = analyzer.analyze()
        table = analyzer.generate_coverage_table(report)
        assert "R1" in table
        assert "R2" in table

    def test_regression_integration(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            harness = RegressionHarness(tmpdir)
            spec = CircuitSpec(
                module_name="and2",
                ports=[
                    Port(name="a", direction="input"),
                    Port(name="b", direction="input"),
                    Port(name="y", direction="output"),
                ],
            )
            harness.add_test(TestCase(
                name="and2_test",
                description="AND gate test",
                circuit_spec=spec,
                stimulus_vectors=[{"a": 0, "b": 0}, {"a": 1, "b": 1}],
            ))
            results = harness.run_all()
            report = harness.generate_report()
            assert "and2_test" in report
            assert len(results) == 1

    def test_regression_json_export(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            harness = RegressionHarness(tmpdir)
            spec = CircuitSpec(module_name="dut", ports=[])
            harness.add_test(TestCase(name="t1", description="Test", circuit_spec=spec))
            harness.run_all()
            out = Path(tmpdir) / "results.json"
            harness.export_results(out)
            data = json.loads(out.read_text())
            assert data["tests"][0]["name"] == "t1"
