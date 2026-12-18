"""Waveform parser: reads VCD files and extracts timing/power metrics."""

from __future__ import annotations

import math
import os
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional


@dataclass
class TimingMetrics:
    """Extracted timing metrics from a VCD."""
    clock_period_ns: float = 10.0
    max_delay_ns: float = 0.0
    min_delay_ns: float = float("inf")
    setup_violations: int = 0
    hold_violations: int = 0
    toggles: Dict[str, int] = field(default_factory=dict)


@dataclass
class PowerEstimate:
    """Rough power estimate from toggle counts."""
    signal: str
    toggle_count: int
    total_samples: int
    toggle_rate: float = 0.0
    estimated_cap_pf: float = 1.0
    voltage_v: float = 1.8
    estimated_energy_pj: float = 0.0

    def __post_init__(self):
        if self.total_samples > 0:
            self.toggle_rate = self.toggle_count / self.total_samples
        self.estimated_energy_pj = (
            self.toggle_count * self.estimated_cap_pf *
            self.voltage_v ** 2
        )


class VCDParser:
    """Parse VCD files to extract signal transitions and metrics."""

    def __init__(self, vcd_path: str | Path):
        self.vcd_path = Path(vcd_path)
        self.signals: Dict[str, List[tuple]] = {}
        self.end_time: int = 0
        self._parse()

    def _parse(self) -> None:
        if not self.vcd_path.exists():
            return
        current_time = 0
        current_scope = ""
        signal_map: Dict[str, str] = {}
        signal_ids: Dict[str, str] = {}

        try:
            with open(self.vcd_path, "r", errors="replace") as fh:
                for line in fh:
                    line = line.strip()
                    if not line or line.startswith("$comment"):
                        continue

                    if line.startswith("$timescale"):
                        continue
                    if line.startswith("$date") or line.startswith("$version"):
                        continue

                    if line.startswith("$scope"):
                        parts = line.split()
                        if len(parts) >= 3:
                            current_scope = parts[2]
                        continue

                    if line.startswith("$upscope"):
                        continue

                    if line.startswith("$var"):
                        parts = line.split()
                        if len(parts) >= 5:
                            var_type = parts[1]
                            width = int(parts[2])
                            id_code = parts[3]
                            name = parts[4]
                            if current_scope:
                                name = f"{current_scope}.{name}"
                            signal_ids[id_code] = name
                            signal_map[name] = id_code
                        continue

                    if line.startswith("$enddefinitions"):
                        continue

                    if line.startswith("#"):
                        current_time = int(line[1:])
                        self.end_time = max(self.end_time, current_time)
                        continue

                    if len(line) >= 2 and line[1] == "$":
                        continue

                    if line[0] in ("0", "1", "x", "X", "z", "Z"):
                        id_code = line[1]
                        value = line[0]
                        name = signal_ids.get(id_code)
                        if name:
                            if name not in self.signals:
                                self.signals[name] = []
                            self.signals[name].append((current_time, value))
                    elif line[0] == "b":
                        parts = line.split()
                        if len(parts) == 2:
                            value = parts[0][1:]
                            id_code = parts[1]
                            name = signal_ids.get(id_code)
                            if name:
                                if name not in self.signals:
                                    self.signals[name] = []
                                self.signals[name].append((current_time, value))

        except Exception:
            pass

    def get_transitions(self, signal_name: str) -> List[tuple]:
        return self.signals.get(signal_name, [])

    def get_toggle_count(self, signal_name: str) -> int:
        transitions = self.get_transitions(signal_name)
        return max(0, len(transitions) - 1)

    def extract_timing(self, clock_signal: str = "clk",
                       sample_signals: Optional[List[str]] = None) -> TimingMetrics:
        metrics = TimingMetrics()
        if not self.signals:
            return metrics

        if sample_signals is None:
            sample_signals = list(self.signals.keys())

        for sig in sample_signals:
            if sig not in self.signals:
                continue
            transitions = self.signals[sig]
            tc = self.get_toggle_count(sig)
            metrics.toggles[sig] = tc

            if tc > 0 and self.end_time > 0:
                delay = self.end_time / tc if tc > 0 else 0
                if tc >= 2:
                    deltas = []
                    for i in range(1, min(len(transitions), 10)):
                        deltas.append(transitions[i][0] - transitions[i - 1][0])
                    if deltas:
                        metrics.max_delay_ns = max(metrics.max_delay_ns, max(deltas))
                        metrics.min_delay_ns = min(metrics.min_delay_ns, min(deltas))

        return metrics

    def extract_power(self, signals: Optional[List[str]] = None,
                      clock_period_ns: float = 10.0) -> List[PowerEstimate]:
        estimates = []
        if signals is None:
            signals = list(self.signals.keys())

        total_samples = self.end_time if self.end_time > 0 else 1

        for sig in signals:
            tc = self.get_toggle_count(sig)
            est = PowerEstimate(
                signal=sig,
                toggle_count=tc,
                total_samples=int(total_samples),
            )
            estimates.append(est)

        return estimates

    def summary(self) -> Dict[str, Any]:
        return {
            "vcd_file": str(self.vcd_path),
            "end_time_ps": self.end_time,
            "end_time_ns": self.end_time / 1000.0,
            "signal_count": len(self.signals),
            "signals": list(self.signals.keys()),
            "toggles": {s: self.get_toggle_count(s) for s in self.signals},
        }


class WaveformAnalyzer:
    """High-level waveform analysis combining VCD parsing with GTKWave."""

    def __init__(self, vcd_path: str | Path):
        self.vcd_path = Path(vcd_path)
        self.parser = VCDParser(vcd_path)

    def has_gtkwave(self) -> bool:
        try:
            subprocess.run(["gtkwave", "--version"], capture_output=True, check=True)
            return True
        except (subprocess.CalledProcessError, FileNotFoundError):
            return False

    def open_gtkwave(self) -> bool:
        if not self.has_gtkwave():
            return False
        try:
            subprocess.Popen(
                ["gtkwave", str(self.vcd_path)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True
        except Exception:
            return False

    def analyze(self, clock_signal: str = "clk") -> Dict[str, Any]:
        timing = self.parser.extract_timing(clock_signal)
        power = self.parser.extract_power()
        summary = self.parser.summary()
        return {
            "timing": {
                "max_delay_ns": timing.max_delay_ns if timing.max_delay_ns != float("inf") else 0,
                "min_delay_ns": timing.min_delay_ns if timing.min_delay_ns != float("inf") else 0,
                "clock_period_ns": timing.clock_period_ns,
                "setup_violations": timing.setup_violations,
                "hold_violations": timing.hold_violations,
                "toggles": dict(timing.toggles),
            },
            "power": [
                {
                    "signal": p.signal,
                    "toggles": p.toggle_count,
                    "toggle_rate": round(p.toggle_rate, 4),
                    "energy_pj": round(p.estimated_energy_pj, 2),
                }
                for p in power
            ],
            "summary": summary,
        }
