# circuit-sim-automation

Python Verilog testbench generation and coverage analysis. An LLM-friendly toolchain that generates Verilog testbenches from circuit specifications, runs Icarus Verilog simulations, parses VCD waveforms to extract timing and power metrics, produces coverage reports mapping design requirements to exercised stimulus, and provides a CI-like regression harness for flagging untested corner cases.

## Status

Functional but early-stage. Core modules work end-to-end: testbench generation, VCD parsing, coverage analysis, and regression harness are all implemented and tested. Full Icarus Verilog simulation requires `iverilog`/`vvp` to be installed. CI loop and multi-agent orchestration are planned. Known gaps are listed in the Limitations section.

## Architecture

```
User circuit spec (JSON / Python dataclass)
        |
        v
  +-------------+
  | tb_generator |  -- Verilog testbench output (*.v)
  +------+------+
         |
         v
  +----------------+      +------------+
  | Icarus Verilog | ---> | VCD file   |
  |  iverilog+vvp  |      +------+-----+
  +----------------+             |
                                 v
  +-----------------+     +-------------+
  |   waveform.py   | <-- | VCD Parser  |
  | WaveformAnalyzer |     +------+------+
  +--------+--------+            |
           |                     v
           |             +--------------+
           +-----------> | coverage.py  |
                         | CoverageReport|
                         +------+-------+
                                |
                                v
                         +--------------+
                         | regression.py |
                         |  Harness      |
                         +------+--------+
                                |
                                v
                         JSON report + flags
```

## ASCII Design Diagram

```
     +-------------------+       +--------------------+
     |  Circuit Spec      |       |  Verilog DUT       |
     |  (Python objects)  |       |  (half_adder.v)    |
     |                    |       |                    |
     |  module_name       |       |  module half_adder |
     |  ports[].name      |       |    input a, b      |
     |  ports[].dir       |       |    output sum, cout|
     |  clock_port        |       |  assign sum = a^b  |
     |  reset_port        |       |  assign cout=a&b   |
     +---------+----------+       +---------+----------+
               |                             |
               v                             v
     +-------------------+       +--------------------+
     | TestbenchGenerator | ---> | tb_half_adder.v    |
     | tb_generator.py    |       |                    |
     |                    |       |  -- Clock gen      |
     |  _module_decl()    |       |  -- Reset seq      |
     |  _clock_gen()      |       |  -- Stimulus vecs  |
     |  _reset_seq()      |       |  -- $monitor       |
     |  _stimulus()       |       |  -- $dumpfile VCD  |
     |  _monitor()        |       +---------+----------+
     |  _vcd_dump()       |                 |
     +---------+----------+                 v
               |                   +-----------------+
               v                   |   iverilog      |
     +-------------------+        |   vvp            |
     | Generated TB       | ----> |   sim.out        |
     | tb_{module}.v      |        +--------+--------+
     +-------------------+                 |
                                            v
                                   +----------------+
                                   | VCD file        |
                                   | tb_*.vcd        |
                                   +--------+--------+
                                            |
                    +-----------------------+-----------------------+
                    |                       |                       |
                    v                       v                       v
           +-----------------+     +-----------------+     +-----------------+
           | VCDParser       |     | WaveformAnalyzer |   | RegressionHarness|
           | -- transitions  |     | -- timing       |   | -- run_all()     |
           | -- toggle counts|     | -- power est.   |   | -- flag_corner() |
           | -- end time     |     | -- GTKWave      |   | -- coverage()    |
           +--------+--------+     +--------+--------+   +--------+---------+
                    |                       |                       |
                    +-----------------------+-----------------------+
                                            |
                                            v
                                   +----------------+
                                   | CoverageReport  |
                                   | -- by_category  |
                                   | -- uncovered    |
                                   | -- to_dict()    |
                                   +-----------------+
```

## Module Reference

| Module | File | Purpose |
|--------|------|---------|
| `tb_generator` | `src/circuit_sim/tb_generator.py` | Generate Verilog testbenches from `CircuitSpec` dataclasses |
| `waveform` | `src/circuit_sim/waveform.py` | Parse VCD files, extract timing/power metrics, GTKWave integration |
| `coverage` | `src/circuit_sim/coverage.py` | Map design requirements to simulation evidence, produce coverage tables |
| `regression` | `src/circuit_sim/regression.py` | CI-like test harness: run, report, flag untested corner cases |
| `benchmarks` | `src/circuit_sim/benchmarks.py` | Pre-built Verilog modules (half adder, full adder, comparator, 4-bit adder) |
| `cli` | `src/circuit_sim/cli.py` | Command-line interface: `generate`, `analyze`, `coverage`, `regress` |

## Design Table

| Circuit | Inputs | Outputs | Clock | Test Vectors | Expected Coverage |
|---------|--------|---------|-------|-------------|-------------------|
| half_adder | a, b (1-bit each) | sum, cout | no | 4 (exhaustive) | 100% |
| full_adder | a, b, cin | sum, cout | no | 8 (exhaustive) | 100% |
| comparator_2bit | a[1:0], b[1:0] | eq, gt, lt | no | 6 | 60% |
| adder_4bit | a[3:0], b[3:0], cin | sum[3:0], cout | no | 5 | 40% |

## Installation

```bash
# Clone
git clone https://github.com/ayushgawai/circuit-sim-automation.git
cd circuit-sim-automation

# Install package
pip install -e .

# Install test dependencies
pip install -e ".[dev]"
```

### Icarus Verilog (required for simulation)

```bash
# Windows (MSYS2)
pacman -S mingw-w64-x86_64-iverilog

# macOS (Homebrew)
brew install icarus-verilog

# Ubuntu/Debian
sudo apt install iverilog

# Verify
iverilog --version
```

No other external dependencies — the project uses only Python standard library.

## Quick Start

### 1. Generate a testbench

```python
from circuit_sim.tb_generator import CircuitSpec, Port, TestbenchGenerator

spec = CircuitSpec(
    module_name="half_adder",
    ports=[
        Port("a", "input", 1),
        Port("b", "input", 1),
        Port("sum", "output", 1),
        Port("cout", "output", 1),
    ],
)

gen = TestbenchGenerator(spec)
gen.write("tb_half_adder.v")
```

### 2. Run simulation

```bash
iverilog -g2012 -o sim.out half_adder.v tb_half_adder.v
vvp sim.out
```

This produces `tb_half_adder.vcd`.

### 3. Analyze waveform

```bash
circuit-sim analyze tb_half_adder.vcd
```

Or in Python:

```python
from circuit_sim.waveform import WaveformAnalyzer

analyzer = WaveformAnalyzer("tb_half_adder.vcd")
results = analyzer.analyze()
print(f"Max delay: {results['timing']['max_delay_ns']} ns")
print(f"Toggles: {results['summary']['toggles']}")
```

### 4. Run coverage analysis

```bash
circuit-sim coverage
```

### 5. Run regression suite

```bash
circuit-sim regress
circuit-sim regress --spec examples/test_spec.json --output results.json
```

## CLI Reference

```
circuit-sim generate <module> [--ports a:input:1 b:input:1 sum:output:1] [--clock clk] [--reset rst] [-o tb.v]
circuit-sim analyze <file.vcd> [--json]
circuit-sim coverage [--requirements reqs.json] [--output analysis.json]
circuit-sim regress [--spec tests.json] [--workdir sim_work] [--output results.json]
```

## Run / Test / Bench Commands

```bash
# Run all tests
python -m pytest tests/ -v

# Run smoke test (no iverilog needed)
python scripts/smoke_test.py

# Generate a testbench for a half adder
python -m circuit_sim generate half_adder -p a:input:1 -p b:input:1 -p sum:output:1 -p cout:output:1

# Run benchmarks
python -c "from circuit_sim.benchmarks import run_benchmarks; import json; print(json.dumps(run_benchmarks(), indent=2))"

# Full regression with JSON export
circuit-sim regress -o results.json
```

## Sanity Run Output

Below is output from the smoke test run without Icarus Verilog installed. When `iverilog` is present, actual simulation results appear.

```
=== Smoke Test Output (no iverilog) ===

[1] Benchmark modules loaded:
  half_adder            : Half adder (a + b = sum, carry)
    Ports: [a:input:1, b:input:1, sum:output:1, cout:output:1], Vectors: 4
    TB size: ~1200 bytes
  full_adder            : Full adder (a + b + cin = sum, cout)
    ...
  comparator_2bit       : 2-bit magnitude comparator
    ...
  adder_4bit            : 4-bit ripple carry adder
    ...

[2] Running regression harness...
  Results: 3 passed, 0 failed (simulation-only mode)
  Note: Without iverilog, tests skip actual simulation but verify
        testbench generation and harness plumbing.

[3] Coverage analysis:
  Requirements: 1/6 covered (16.7%)
  functional: 0.0%
  timing: 0.0%
  corner: 0.0%

[4] Corner case flags: 3
  [HIGH] and2_test: No matching evidence found in simulation output
  [HIGH] coverage: Uncovered requirement REQ-02
  [MEDIUM] and2_test: No matching evidence found in simulation output
```

With `iverilog` installed, the actual simulation runs produce full coverage results and VCD data.

## Honest Limitations

- **No iverilog = no real simulation.** The regression harness gracefully skips when `iverilog`/`vvp` are missing, but only testbench generation and report scaffolding run. You need Icarus Verilog for actual waveform data.
- **VCD parsing is a lightweight implementation.** The custom parser handles standard VCD format but may not support all vendor-specific extensions. For complex waveforms, prefer GTKWave or `pyvcd`.
- **Power estimation is rough.** Toggle count * C * V^2 gives a ballpark. Real power analysis needs synthesis-level switching activity and accurate capacitance models.
- **Coverage is requirement-mapping, not code coverage.** Functional coverage checks if requirements have evidence. It does NOT do line/expression/FSM coverage like commercial tools.
- **No FSM analysis or constraint solving.** There is no automatic identification of unreachable FSM states or formal verification integration.
- **Windows support for iverilog requires MSYS2.** Pre-built Windows binaries are available but require MSYS2/Cygwin environment.
- **Test stimulus is hand-authored or exhaustive for small circuits.** Automatic stimulus generation (C-like) for large state machines is not yet implemented.
- **Single-threaded regression.** The harness runs tests sequentially. Parallel execution is a planned optimization.

## Project Structure

```
circuit-sim-automation/
├── src/circuit_sim/
│   ├── __init__.py          # Package init
│   ├── tb_generator.py      # Verilog testbench generation
│   ├── waveform.py          # VCD parsing & waveform analysis
│   ├── coverage.py          # Coverage analysis & reporting
│   ├── regression.py        # Regression test harness
│   ├── benchmarks.py        # Benchmark module library
│   ├── cli.py               # Command-line interface
│   └── __main__.py          # python -m circuit_sim entry point
├── tests/
│   └── test_circuit_sim.py  # Unit & integration tests
├── benchmarks/
│   └── half_adder/          # Benchmark Verilog modules
├── examples/
│   ├── counter/
│   │   ├── half_adder.v
│   │   └── full_adder.v
│   └── test_spec.json       # Example test specification
├── scripts/
│   ├── smoke_test.py        # Quick validation script
│   └── run_tests.py         # Test runner
├── pyproject.toml           # Build configuration
├── requirements.txt         # Dependencies (stdlib only + iverilog)
├── LICENSE                  # MIT License
├── README.md                # This file
└── .gitignore
```

## License

MIT License — Copyright (c) 2026 Ayush Gawai
