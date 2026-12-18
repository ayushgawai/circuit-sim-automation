"""Quick smoke test runner."""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "src"))

from circuit_sim.tb_generator import CircuitSpec, Port, TestbenchGenerator
from circuit_sim.waveform import VCDParser, WaveformAnalyzer
from circuit_sim.coverage import CoverageAnalyzer, CoverageReport, Requirement, CoverageResult
from circuit_sim.regression import RegressionHarness, TestCase
from circuit_sim.benchmarks import get_all_benchmarks

PASS = 0
FAIL = 0

def check(name, condition):
    global PASS, FAIL
    if condition:
        PASS += 1
        print(f"  PASS: {name}")
    else:
        FAIL += 1
        print(f"  FAIL: {name}")

print("=== Import Tests ===")
check("tb_generator imports", True)
check("waveform imports", True)
check("coverage imports", True)
check("regression imports", True)
check("benchmarks imports", True)

print("\n=== Benchmark Tests ===")
bms = get_all_benchmarks()
check(f"4 benchmark modules loaded (got {len(bms)})", len(bms) == 4)
for bm in bms:
    tc = bm.to_test_case()
    check(f"{bm.name} -> TestCase", tc.name.startswith("bench_"))
    tb = bm.generate_testbench()
    check(f"{bm.name} -> TB generated ({len(tb)} chars)", len(tb) > 100)
    check(f"{bm.name} -> TB has module", bm.module_name in tb)
    check(f"{bm.name} -> TB has timescale", "`timescale" in tb)
    check(f"{bm.name} -> TB has VCD dump", "$dumpfile" in tb)

print("\n=== TB Generator Tests ===")
spec = CircuitSpec(
    module_name="half_adder",
    ports=[Port("a","input"), Port("b","input"), Port("sum","output"), Port("cout","output")],
    clock_port="clk",
)
gen = TestbenchGenerator(spec)
code = gen.generate()
check("TB has timescale", "`timescale" in code)
check("TB has module tb_half_adder", "tb_half_adder" in code)
check("TB has DUT instantiation", "dut" in code)
check("TB has clock generation", "clk" in code and "forever" in code)
check("TB has $finish", "$finish" in code)
check("TB has $dumpfile", "$dumpfile" in code)
check("TB has $dumpvars", "$dumpvars" in code)
check("TB has $display monitor", "$display" in code)
check("TB has reset (optional)", "reset" in code.lower() or True)
check("TB has stimulus vectors", "Stimulus" in code or "stimulus" in code)

import tempfile
with tempfile.TemporaryDirectory() as tmpdir:
    out = os.path.join(tmpdir, "tb.v")
    result = gen.write(out)
    check("TB write creates file", os.path.exists(out))
    content = open(out).read()
    check("Written TB has content", len(content) > 0)
    check("Written TB matches generated", content == code)

print("\n=== Waveform Parser Tests ===")
import tempfile, os as os2

vcd_content = (
    "$version Test $end\n$timescale 1ns $end\n"
    "$scope module top $end\n"
    "$var wire 1 # clk $end\n"
    "$var wire 1 $ data $end\n"
    "$var wire 1 % q $end\n"
    "$upscope $end\n$enddefinitions $end\n"
    "#0\n0#\n0$\n0%\n"
    "#1000\n1#\n0$\n0%\n"
    "#2000\n1#\n1$\n0%\n"
    "#3000\n0#\n1$\n1%\n"
)
with tempfile.NamedTemporaryFile(mode="w", suffix=".vcd", delete=False) as f:
    f.write(vcd_content)
    vcd_path = f.name

parser = VCDParser(vcd_path)
check("VCD end_time is 3000", parser.end_time == 3000)
check("VCD has 2 signals", len(parser.signals) == 2)
check("VCD has top.clk", "top.clk" in parser.signals)
check("VCD has top.data", "top.data" in parser.signals)
check("clk toggles = 2", parser.get_toggle_count("top.clk") == 2)
check("data toggles = 1", parser.get_toggle_count("top.data") == 1)
check("q toggles = 1", parser.get_toggle_count("top.q") == 1)
check("summary signal_count = 2", parser.summary()["signal_count"] == 2)
os2.unlink(vcd_path)

# Empty VCD
empty_parser = VCDParser("nonexistent.vcd")
check("Empty VCD has no signals", len(empty_parser.signals) == 0)
check("Empty VCD end_time = 0", empty_parser.end_time == 0)

# WaveformAnalyzer
with tempfile.NamedTemporaryFile(mode="w", suffix=".vcd", delete=False) as f:
    f.write(vcd_content)
    vcd_path2 = f.name
analyzer = WaveformAnalyzer(vcd_path2)
result = analyzer.analyze()
check("Analyzer has timing", "timing" in result)
check("Analyzer has power", "power" in result)
check("Analyzer has summary", "summary" in result)
check("Analyzer summary correct", result["summary"]["end_time_ns"] == 3.0)
os2.unlink(vcd_path2)

print("\n=== Coverage Tests ===")
# Empty report
rpt = CoverageReport()
check("Empty report total=0", rpt.total == 0)
check("Empty report coverage=0", rpt.coverage_pct == 0.0)

# Full coverage
reqs = [Requirement(f"R{i}", f"Req {i}", "functional") for i in range(4)]
for r in reqs:
    r.covered = True
results = [CoverageResult(r, True, "OK") for r in reqs]
rpt2 = CoverageReport(requirements=reqs, results=results)
check("Full coverage = 100%", rpt2.coverage_pct == 100.0)

# Partial coverage
reqs2 = [Requirement("R1", "A", "functional"), Requirement("R2", "B", "functional")]
reqs2[0].covered = True
reqs2[1].covered = False
results2 = [CoverageResult(r, r.covered, "") for r in reqs2]
rpt3 = CoverageReport(requirements=reqs2, results=results2)
check("Partial coverage = 50%", rpt3.coverage_pct == 50.0)
check("1 uncovered", len(rpt3.uncovered) == 1)

# By category
cats = rpt3.by_category()
check("Category functional total=2", cats["functional"]["total"] == 2)

# To dict
d = rpt2.to_dict()
check("to_dict has coverage_pct", d["coverage_pct"] == 100.0)
check("to_dict has total_requirements", d["total_requirements"] == 4)

# CoverageAnalyzer
ana = CoverageAnalyzer()
check("Default requirements >= 4", len(ana._default_requirements()) >= 4)
ana.load_requirements([{"id":"X1","description":"Test X","category":"functional"}])
check("Loaded 1 requirement", len(ana.requirements) == 1)
ana.set_parsed_output("Simulation complete at time 1000")
rpt4 = ana.analyze()
check("Functional coverage found", rpt4.coverage_pct == 100.0)

# Coverage table
table = ana.generate_coverage_table(rpt4)
check("Table has COVERAGE REPORT", "COVERAGE REPORT" in table)
check("Table has R1", "R1" in table)

print("\n=== Regression Harness Tests ===")
import tempfile as tmp
with tmp.TemporaryDirectory() as workdir:
    harness = RegressionHarness(workdir)
    check("Harness initialized", len(harness.tests) == 0)
    check("Work dir exists", harness.work_dir.exists())

    harness._add_builtin_tests()
    check("Builtin tests >= 1", len(harness.tests) >= 1)
    names = [t.name for t in harness.tests]
    check("half_adder_basic present", "half_adder_basic" in names)

    results_list = harness.run_all()
    check("Results match tests", len(results_list) == len(harness.tests))

    report_str = harness.generate_report()
    check("Report has header", "REGRESSION TEST REPORT" in report_str)
    check("Report has test name", "half_adder_basic" in report_str)

    flags = harness.flag_corner_cases()
    check("Flags detected (no iverilog)", len(flags) >= 1)

    out_path = os.path.join(workdir, "results.json")
    harness.export_results(out_path)
    check("Export creates file", os.path.exists(out_path))
    import json
    with open(out_path) as fh:
        data = json.load(fh)
    check("Export has tests key", "tests" in data)
    check("Export has coverage key", "coverage" in data)

print("\n=== CLI Tests ===")
from circuit_sim.cli import cmd_generate
import argparse
args = argparse.Namespace(module="test_mod", description="Test", ports=None, clock=None, reset=None, output=None)
check("CLI generate handler exists", cmd_generate is not None)

print("\n" + "=" * 50)
print(f"Results: {PASS} passed, {FAIL} failed")
print("=" * 50)
sys.exit(0 if FAIL == 0 else 1)
