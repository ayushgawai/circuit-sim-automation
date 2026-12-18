"""Command-line interface for circuit-sim-automation."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .tb_generator import CircuitSpec, Port, TestbenchGenerator
from .coverage import CoverageAnalyzer, Requirement
from .regression import RegressionHarness, TestCase


def cmd_generate(args: argparse.Namespace) -> int:
    """Generate a Verilog testbench from a circuit spec."""
    spec = CircuitSpec(
        module_name=args.module,
        description=args.description or "",
        clock_port=args.clock,
        reset_port=args.reset,
    )

    for p in args.ports or []:
        parts = p.split(":")
        name = parts[0]
        direction = parts[1] if len(parts) > 1 else "input"
        width = int(parts[2]) if len(parts) > 2 else 1
        spec.ports.append(Port(name=name, direction=direction, width=width))

    gen = TestbenchGenerator(spec)
    out = Path(args.output or f"tb_{args.module}.v")
    gen.write(out)
    print(f"Testbench written to {out}")
    return 0


def cmd_analyze(args: argparse.Namespace) -> int:
    """Analyze a VCD waveform file."""
    from .waveform import WaveformAnalyzer

    vcd = Path(args.vcd)
    if not vcd.exists():
        print(f"Error: VCD file not found: {vcd}", file=sys.stderr)
        return 1

    analyzer = WaveformAnalyzer(vcd)
    results = analyzer.analyze()

    if args.json:
        print(json.dumps(results, indent=2))
    else:
        print(f"VCD Analysis: {vcd}")
        print(f"  End time: {results['summary']['end_time_ns']:.2f} ns")
        print(f"  Signals: {results['summary']['signal_count']}")
        print(f"  Toggles: {results['summary']['toggles']}")
        print()
        print("Timing:")
        print(f"  Max delay: {results['timing']['max_delay_ns']:.2f} ns")
        print(f"  Min delay: {results['timing']['min_delay_ns']:.2f} ns")
        print()
        print("Power (estimated):")
        for p in results["power"]:
            print(f"  {p['signal']:20s}: {p['toggles']} toggles, "
                  f"rate={p['toggle_rate']:.4f}, E={p['energy_pj']:.2f} pJ")

    return 0


def cmd_coverage(args: argparse.Namespace) -> int:
    """Run coverage analysis."""
    analyzer = CoverageAnalyzer()

    if args.requirements and Path(args.requirements).exists():
        with open(args.requirements) as fh:
            specs = json.load(fh)
        analyzer.load_requirements(specs)
    else:
        analyzer.load_requirements(analyzer._default_requirements())

    if args.output and Path(args.output).exists():
        with open(args.output) as fh:
            vcd_data = json.load(fh)
        analyzer.set_vcd_data(vcd_data)

    report = analyzer.analyze()
    print(analyzer.generate_coverage_table(report))
    return 0


def cmd_regress(args: argparse.Namespace) -> int:
    """Run regression test suite."""
    harness = RegressionHarness(args.workdir)

    if not harness.has_iverilog():
        print("Warning: iverilog not found. Running in simulation-only mode.",
              file=sys.stderr)

    if args.spec:
        spec_path = Path(args.spec)
        if spec_path.exists():
            data = json.loads(spec_path.read_text())
            for t in data.get("tests", []):
                ports = [Port(**p) for p in t.get("ports", [])]
                spec = CircuitSpec(
                    module_name=t["module"],
                    ports=ports,
                    clock_port=t.get("clock"),
                    reset_port=t.get("reset"),
                )
                harness.add_test(TestCase(
                    name=t["name"],
                    description=t.get("description", ""),
                    circuit_spec=spec,
                    stimulus_vectors=t.get("vectors", []),
                    tags=t.get("tags", []),
                ))

    if not harness.tests:
        harness._add_builtin_tests()

    print(f"Running {len(harness.tests)} regression tests...")
    results = harness.run_all()
    report = harness.generate_report()
    print(report)

    if args.output:
        harness.export_results(args.output)
        print(f"\nResults exported to {args.output}")

    flags = harness.flag_corner_cases()
    if flags:
        print(f"\nWARNING: {len(flags)} corner case issues flagged:")
        for f in flags:
            print(f"  [{f['severity'].upper()}] {f['test']}: {f['issue']}")

    return 0 if all(r.passed for r in results) else 1


def _add_builtin_tests(self) -> None:
    """Add built-in test cases for common circuits."""
    half_adder = CircuitSpec(
        module_name="half_adder",
        ports=[
            Port(name="a", direction="input", width=1),
            Port(name="b", direction="input", width=1),
            Port(name="sum", direction="output", width=1),
            Port(name="cout", direction="output", width=1),
        ],
        clock_port=None,
        reset_port=None,
    )
    vectors = [
        {"a": 0, "b": 0},
        {"a": 0, "b": 1},
        {"a": 1, "b": 0},
        {"a": 1, "b": 1},
    ]
    self.add_test(TestCase(
        name="half_adder_basic",
        description="Half adder: all input combinations",
        circuit_spec=half_adder,
        stimulus_vectors=vectors,
        tags=["functional", "corner"],
    ))
    self.add_test(TestCase(
        name="half_adder_all_zeros",
        description="Half adder: a=0, b=0 corner case",
        circuit_spec=half_adder,
        stimulus_vectors=[{"a": 0, "b": 0}],
        tags=["corner", "all_zeros"],
    ))
    self.add_test(TestCase(
        name="half_adder_all_ones",
        description="Half adder: a=1, b=1 corner case",
        circuit_spec=half_adder,
        stimulus_vectors=[{"a": 1, "b": 1}],
        tags=["corner", "all_ones"],
    ))


RegressionHarness._add_builtin_tests = _add_builtin_tests


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="circuit-sim",
        description="Verilog testbench generation and coverage analysis",
    )
    parser.add_argument("--version", action="version", version="circuit-sim-automation 0.1.0")
    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    # generate
    gen_parser = subparsers.add_parser("generate", help="Generate a Verilog testbench")
    gen_parser.add_argument("module", help="Module name")
    gen_parser.add_argument("--description", "-d", help="Module description")
    gen_parser.add_argument("--ports", "-p", nargs="+",
                            help="Ports as name:direction:width (e.g. a:input:1)")
    gen_parser.add_argument("--clock", help="Clock signal name")
    gen_parser.add_argument("--reset", help="Reset signal name")
    gen_parser.add_argument("--output", "-o", help="Output file path")

    # analyze
    ana_parser = subparsers.add_parser("analyze", help="Analyze VCD waveform")
    ana_parser.add_argument("vcd", help="Path to VCD file")
    ana_parser.add_argument("--json", action="store_true", help="Output as JSON")

    # coverage
    cov_parser = subparsers.add_parser("coverage", help="Run coverage analysis")
    cov_parser.add_argument("--requirements", "-r", help="Path to requirements JSON")
    cov_parser.add_argument("--output", "-o", help="Path to VCD analysis JSON")

    # regress
    reg_parser = subparsers.add_parser("regress", help="Run regression suite")
    reg_parser.add_argument("--spec", "-s", help="Path to test spec JSON")
    reg_parser.add_argument("--workdir", "-w", default="sim_work",
                            help="Working directory for simulations")
    reg_parser.add_argument("--output", "-o", help="Export results to JSON")

    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        return 0

    commands = {
        "generate": cmd_generate,
        "analyze": cmd_analyze,
        "coverage": cmd_coverage,
        "regress": cmd_regress,
    }

    handler = commands.get(args.command)
    if handler:
        return handler(args)
    else:
        parser.print_help()
        return 1


if __name__ == "__main__":
    sys.exit(main())
