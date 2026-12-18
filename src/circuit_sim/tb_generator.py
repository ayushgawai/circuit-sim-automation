"""Verilog testbench generator from circuit specifications."""

from __future__ import annotations

import textwrap
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import List, Optional


@dataclass
class Port:
    """A Verilog module port."""
    name: str
    direction: str  # "input", "output", "inout"
    width: int = 1
    signed: bool = False


@dataclass
class CircuitSpec:
    """Specification for a circuit module."""
    module_name: str
    ports: List[Port] = field(default_factory=list)
    description: str = ""
    clock_port: Optional[str] = None
    reset_port: Optional[str] = None
    parameters: dict = field(default_factory=dict)


class TestbenchGenerator:
    """Generates Verilog testbenches from CircuitSpec objects."""

    def __init__(self, spec: CircuitSpec, time_unit: str = "1ns",
                 time_precision: str = "1ps"):
        self.spec = spec
        self.time_unit = time_unit
        self.time_precision = time_precision

    def _header(self) -> str:
        return textwrap.dedent(f"""\
            `timescale {self.time_unit} / {self.time_precision}
            // Auto-generated testbench
            // Module: {self.spec.module_name}
            // Generated: {datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S UTC")}
            // circuit-sim-automation v0.1.0
        """)

    def _module_declaration(self) -> str:
        s = self.spec
        param_block = ""
        if s.parameters:
            params = ", ".join(f"parameter {k} = {v}" for k, v in s.parameters.items())
            param_block = f"  #({params})\n  "

        port_lines = []
        for p in s.ports:
            w = f"[{p.width - 1}:0] " if p.width > 1 else ""
            port_lines.append(f"    .{p.name} ({w}{p.name})")

        ports_str = ",\n".join(port_lines)
        return textwrap.dedent(f"""\
            module tb_{s.module_name};

              {param_block}{s.module_name} dut (
            {ports_str}
              );

        """)

    def _clock_gen(self) -> str:
        lines = []
        clk = self.spec.clock_port
        if clk:
            period_ns = 10  # default 100 MHz
            lines.append(textwrap.dedent(f"""\
                // Clock generation
                reg {clk};
                initial begin
                  {clk} = 0;
                  forever #({period_ns // 2}) {clk} = ~{clk};
                end
            """))
        return "\n".join(lines)

    def _reset_seq(self) -> str:
        lines = []
        rst = self.spec.reset_port
        if rst:
            lines.append(textwrap.dedent(f"""\
                // Reset sequence
                reg {rst};
                initial begin
                  {rst} = 1;
                  #(15);
                  {rst} = 0;
                end
            """))
        return "\n".join(lines)

    def _stimulus(self) -> str:
        s = self.spec
        inputs = [p for p in s.ports if p.direction == "input"]
        reg_decls = []
        for p in inputs:
            w = f"[{p.width - 1}:0] " if p.width > 1 else ""
            reg_decls.append(f"  reg  {w}{p.name};")

        wires = [p for p in s.ports if p.direction == "output"]
        wire_decls = []
        for p in wires:
            w = f"[{p.width - 1}:0] " if p.width > 1 else ""
            wire_decls.append(f"  wire {w}{p.name};")

        stim = []
        stim.append("  // Stimulus vectors")
        stim.append("  initial begin")
        stim.append("    // Initialize inputs")
        for p in inputs:
            if p.width > 1:
                stim.append(f"    {p.name} = {p.width}'h0;")
            else:
                stim.append(f"    {p.name} = 1'b0;")

        stim.append("")
        stim.append("    // Wait for reset de-assertion")
        if s.reset_port:
            stim.append(f"    @(negedge {s.reset_port});")
            stim.append("    #(2);")
        elif s.clock_port:
            stim.append(f"    @(posedge {s.clock_port});")
            stim.append("    #(2);")
        else:
            stim.append("    #(10);")

        stim.append("")
        stim.append("    // Apply stimulus vectors")
        stim.append("    $display(\"%t | Starting stimulus\", $time);")

        max_val = (1 << min(p.width for p in inputs)) if inputs else 4
        for i in range(min(max_val, 16)):
            if len(inputs) >= 2:
                stim.append(f"    // Vector {i}")
                for p in inputs:
                    bit = (i >> (inputs.index(p) % 8)) & 1
                    stim.append(f"    {p.name} = 1'b{bit};")
                stim.append("    @(posedge clk); #(1);")
            elif inputs:
                p = inputs[0]
                if p.width > 1:
                    stim.append(f"    {p.name} = {p.width}'h{i:X};")
                else:
                    stim.append(f"    {p.name} = 1'b{i & 1};")
                stim.append("    @(posedge clk); #(1);")

        stim.append("")
        stim.append("    $display(\"%t | Simulation complete\", $time);")
        stim.append("    $finish;")
        stim.append("  end")
        stim.append("")

        return "\n".join(reg_decls + [""] + wire_decls + [""] + stim)

    def _monitor(self) -> str:
        s = self.spec
        sigs = ", ".join(p.name for p in s.ports)
        clk_edge = f"@(posedge {s.clock_port})" if s.clock_port else ""
        return textwrap.dedent(f"""\
            // Monitor
            initial begin
              $display("\\n");
              $display("Time    | {' | '.join(p.name.center(12) for p in s.ports)}");
              $display("---------+{'--+'.join('-' * 12 for _ in s.ports)}");
              {clk_edge} $display("%8t | {sigs}", $time, {sigs});
            end
        """)

    def _vcd_dump(self) -> str:
        depth = min(len(self.spec.ports) + 2, 10)
        return textwrap.dedent(f"""\
            // VCD waveform dump
            initial begin
              $dumpfile("tb_{self.spec.module_name}.vcd");
              $dumpvars({depth}, tb_{self.spec.module_name}.*);
            end
        """)

    def generate(self) -> str:
        parts = [
            self._header(),
            self._module_declaration(),
            self._clock_gen(),
            self._reset_seq(),
            self._stimulus(),
            self._monitor(),
            self._vcd_dump(),
            "endmodule\n",
        ]
        return "\n".join(p for p in parts if p)

    def write(self, path: str | Path) -> Path:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(self.generate())
        return p
