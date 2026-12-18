#!/usr/bin/env python3
"""
Run a quick smoke test: generate testbenches for all benchmark modules
and run them through the regression harness.
"""

import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from circuit_sim.benchmarks import get_all_benchmarks, run_benchmarks
from circuit_sim.regression import RegressionHarness


def main():
    print("=" * 60)
    print("circuit-sim-automation Smoke Test")
    print("=" * 60)

    # Print benchmark info
    print("\n[1] Benchmark modules loaded:")
    results = run_benchmarks()
    for name, info in results.items():
        print(f"  {name:25s}: {info['description']}")
        print(f"    Ports: {info['ports']}, Vectors: {info['test_vectors']}")
        print(f"    TB size: {info['tb_generated']} bytes")

    # Run regression tests
    print("\n[2] Running regression harness...")
    harness = RegressionHarness()
    harness._add_builtin_tests()
    results = harness.run_all()

    passed = sum(1 for r in results if r.passed)
    failed = len(results) - passed
    print(f"\n  Results: {passed} passed, {failed} failed out of {len(results)}")

    if failed > 0:
        print("  FAILED tests:")
        for r in results:
            if not r.passed:
                print(f"    - {r.test_name}: {r.error_message[:80]}")

    # Coverage analysis
    print("\n[3] Coverage analysis:")
    report = harness.analyze_coverage()
    print(f"  Requirements: {report.covered_count}/{report.total} covered ({report.coverage_pct:.1f}%)")
    for cat, stats in report.by_category().items():
        pct = stats["covered"] / stats["total"] * 100 if stats["total"] > 0 else 0
        print(f"    {cat}: {pct:.1f}%")

    # Corner cases
    flags = harness.flag_corner_cases()
    if flags:
        print(f"\n[4] Corner case flags: {len(flags)}")
        for f in flags:
            print(f"  [{f['severity'].upper()}] {f['test']}: {f['issue'][:60]}")
    else:
        print("\n[4] No corner case issues flagged")

    print("\n" + "=" * 60)
    if failed == 0:
        print("SMOKE TEST: PASSED")
    else:
        print("SMOKE TEST: PARTIAL (expected without iverilog installed)")
    print("=" * 60)

    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
