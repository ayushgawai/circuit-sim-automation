"""Benchmark suite: pre-built Verilog modules for performance testing."""

from __future__ import annotations

from dataclasses import dataclass
from typing import List

from circuit_sim.tb_generator import CircuitSpec, Port, TestbenchGenerator
from circuit_sim.regression import TestCase


@dataclass
class BenchmarkModule:
    """A benchmark Verilog module with spec and expected metrics."""
    name: str
    description: str
    module_name: str
    ports: List[Port]
    verilog_source: str
    test_vectors: List[dict]
    expected_coverage: float = 75.0

    def to_test_case(self) -> TestCase:
        spec = CircuitSpec(
            module_name=self.module_name,
            ports=self.ports,
            description=self.description,
        )
        return TestCase(
            name=f"bench_{self.name}",
            description=f"Benchmark: {self.description}",
            circuit_spec=spec,
            stimulus_vectors=self.test_vectors,
            tags=["benchmark"],
        )

    def generate_testbench(self) -> str:
        gen = TestbenchGenerator(self.circuit_spec())
        return gen.generate()

    def circuit_spec(self) -> CircuitSpec:
        return CircuitSpec(
            module_name=self.module_name,
            ports=self.ports,
            description=self.description,
        )


def half_adder_benchmark() -> BenchmarkModule:
    """Half adder: 2-bit input, sum+carry output."""
    return BenchmarkModule(
        name="half_adder",
        description="Half adder (a + b = sum, carry)",
        module_name="half_adder",
        ports=[
            Port("a", "input", 1),
            Port("b", "input", 1),
            Port("sum", "output", 1),
            Port("cout", "output", 1),
        ],
        verilog_source="""
module half_adder(input a, input b, output sum, output cout);
  assign sum = a ^ b;
  assign cout = a & b;
endmodule
""",
        test_vectors=[
            {"a": 0, "b": 0},
            {"a": 0, "b": 1},
            {"a": 1, "b": 0},
            {"a": 1, "b": 1},
        ],
        expected_coverage=100.0,
    )


def full_adder_benchmark() -> BenchmarkModule:
    """Full adder: 3-bit input, sum+carry output."""
    return BenchmarkModule(
        name="full_adder",
        description="Full adder (a + b + cin = sum, cout)",
        module_name="full_adder",
        ports=[
            Port("a", "input", 1),
            Port("b", "input", 1),
            Port("cin", "input", 1),
            Port("sum", "output", 1),
            Port("cout", "output", 1),
        ],
        verilog_source="""
module full_adder(input a, input b, input cin, output sum, output cout);
  assign sum = a ^ b ^ cin;
  assign cout = (a & b) | (b & cin) | (a & cin);
endmodule
""",
        test_vectors=[
            {"a": 0, "b": 0, "cin": 0},
            {"a": 0, "b": 0, "cin": 1},
            {"a": 0, "b": 1, "cin": 0},
            {"a": 0, "b": 1, "cin": 1},
            {"a": 1, "b": 0, "cin": 0},
            {"a": 1, "b": 0, "cin": 1},
            {"a": 1, "b": 1, "cin": 0},
            {"a": 1, "b": 1, "cin": 1},
        ],
        expected_coverage=100.0,
    )


def two_bit_comparator_benchmark() -> BenchmarkModule:
    """2-bit magnitude comparator."""
    return BenchmarkModule(
        name="comparator_2bit",
        description="2-bit magnitude comparator",
        module_name="comparator_2bit",
        ports=[
            Port("a", "input", 2),
            Port("b", "input", 2),
            Port("eq", "output", 1),
            Port("gt", "output", 1),
            Port("lt", "output", 1),
        ],
        verilog_source="""
module comparator_2bit(input [1:0] a, input [1:0] b,
                        output eq, output gt, output lt);
  wire [3:0] diff;
  assign diff = a - b;
  assign eq = (diff == 4'b0000);
  assign gt = (diff[3] == 0) & (diff != 4'b0000);
  assign lt = diff[3];
endmodule
""",
        test_vectors=[
            {"a": 0, "b": 0}, {"a": 1, "b": 0}, {"a": 2, "b": 1},
            {"a": 3, "b": 3}, {"a": 0, "b": 3}, {"a": 3, "b": 0},
        ],
        expected_coverage=60.0,
    )


def four_bit_adder_benchmark() -> BenchmarkModule:
    """4-bit ripple carry adder."""
    return BenchmarkModule(
        name="adder_4bit",
        description="4-bit ripple carry adder",
        module_name="adder_4bit",
        ports=[
            Port("a", "input", 4),
            Port("b", "input", 4),
            Port("cin", "input", 1),
            Port("sum", "output", 4),
            Port("cout", "output", 1),
        ],
        verilog_source="""
module adder_4bit(input [3:0] a, input [3:0] b, input cin,
                  output [3:0] sum, output cout);
  assign {{cout, sum}} = a + b + cin;
endmodule
""",
        test_vectors=[
            {"a": 0, "b": 0, "cin": 0},
            {"a": 15, "b": 0, "cin": 0},
            {"a": 0, "b": 15, "cin": 0},
            {"a": 7, "b": 8, "cin": 0},
            {"a": 15, "b": 15, "cin": 1},
        ],
        expected_coverage=40.0,
    )


def get_all_benchmarks() -> List[BenchmarkModule]:
    return [
        half_adder_benchmark(),
        full_adder_benchmark(),
        two_bit_comparator_benchmark(),
        four_bit_adder_benchmark(),
    ]


def run_benchmarks() -> dict:
    """Run all benchmarks and return results."""
    results = {}
    for bench in get_all_benchmarks():
        tb = TestbenchGenerator(bench.circuit_spec())
        results[bench.name] = {
            "description": bench.description,
            "module": bench.module_name,
            "ports": [{"name": p.name, "dir": p.direction, "width": p.width}
                      for p in bench.ports],
            "test_vectors": len(bench.test_vectors),
            "expected_coverage": bench.expected_coverage,
            "tb_generated": len(tb.generate()),
        }
    return results
