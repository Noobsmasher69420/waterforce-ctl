"""CPU-Werte für die Live-Anzeige (Temperatur, Takt, Kerne/Threads, Last, Leistung)."""
from __future__ import annotations

import glob
import os
import time

from .protocol import LiveValues


def _read(path: str) -> str | None:
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return None


def cpu_temp() -> float:
    """k10temp (AMD, Tctl/Tdie) oder coretemp (Intel, Package)."""
    for hw in glob.glob("/sys/class/hwmon/hwmon*"):
        name = _read(os.path.join(hw, "name"))
        if name not in ("k10temp", "zenpower", "coretemp"):
            continue
        best = None
        for lab in sorted(glob.glob(os.path.join(hw, "temp*_label"))):
            label = _read(lab) or ""
            if label in ("Tctl", "Tdie") or label.startswith("Package"):
                v = _read(lab.replace("_label", "_input"))
                if v:
                    best = int(v) / 1000
                    if label != "Tctl":  # Tdie/Package bevorzugen, falls vorhanden
                        return best
        if best is not None:
            return best
        v = _read(os.path.join(hw, "temp1_input"))
        if v:
            return int(v) / 1000
    return 0.0


def clock_mhz() -> float:
    """Höchster aktueller Kerntakt, wie im Control Center (z. B. 5,1 GHz unter Last)."""
    vals = []
    for p in glob.glob("/sys/devices/system/cpu/cpu[0-9]*/cpufreq/scaling_cur_freq"):
        v = _read(p)
        if v and v.isdigit():
            vals.append(int(v) / 1000)
    return max(vals) if vals else 0.0


def topology() -> tuple[int, int]:
    """(Kerne, Threads)"""
    threads = os.cpu_count() or 0
    cores = set()
    for cpu in glob.glob("/sys/devices/system/cpu/cpu[0-9]*/topology"):
        pkg = _read(os.path.join(cpu, "physical_package_id"))
        core = _read(os.path.join(cpu, "core_id"))
        if core is not None:
            cores.add((pkg, core))
    return (len(cores) or threads), threads


class CpuLoad:
    def __init__(self):
        self._last = self._sample()

    @staticmethod
    def _sample() -> tuple[int, int]:
        with open("/proc/stat") as f:
            parts = [int(x) for x in f.readline().split()[1:]]
        idle = parts[3] + (parts[4] if len(parts) > 4 else 0)
        return idle, sum(parts)

    def percent(self) -> float:
        idle, total = self._sample()
        li, lt = self._last
        self._last = (idle, total)
        dt = total - lt
        return 0.0 if dt <= 0 else 100.0 * (1 - (idle - li) / dt)


class CpuPower:
    """Paketleistung über RAPL (powercap). Braucht Root-Rechte, sonst 0 W."""

    def __init__(self):
        self.path = None
        for d in glob.glob("/sys/class/powercap/*rapl*:0"):
            if _read(os.path.join(d, "name")) == "package-0":
                self.path = os.path.join(d, "energy_uj")
                break
        self._last = self._sample()

    def _sample(self):
        if not self.path:
            return None
        v = _read(self.path)
        return (int(v), time.monotonic()) if v and v.isdigit() else None

    def watts(self) -> float:
        now = self._sample()
        last, self._last = self._last, now
        if not now or not last or now[1] <= last[1] or now[0] < last[0]:
            return 0.0
        return (now[0] - last[0]) / 1e6 / (now[1] - last[1])


class LiveCollector:
    def __init__(self):
        self.load = CpuLoad()
        self.power = CpuPower()
        self.cores, self.threads = topology()

    def collect(self) -> LiveValues:
        return LiveValues(
            cpu_temp=cpu_temp(),
            threads=self.threads,
            clock_mhz=clock_mhz(),
            cores=self.cores,
            load=self.load.percent(),
            power=self.power.watts(),
        )
