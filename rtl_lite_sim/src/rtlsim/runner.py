"""rtl_lite_sim フェーズ6: RTLソース+シナリオを受け取り、Simulatorを自動操作するランナー。"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from collections.abc import Sequence

from .api import Simulator
from .scenario import ExpectAllStep, ExpectStep, MemoryModelStep, Scenario, SetStep, TableStep, TickStep, parse_scenario


@dataclass
class RunResult:
    passed: bool
    checks: list[dict] = field(default_factory=list)
    waveform: list[dict] = field(default_factory=list)
    pre_edge_waveform: list[dict] = field(default_factory=list)
    simulator: Simulator | None = None

    def to_dict(self) -> dict:
        return {"passed": self.passed, "checks": self.checks, "waveform": self.waveform}


def _run_step(sim: Simulator, step, index: int, checks: list[dict]) -> None:
    if isinstance(step, SetStep):
        for name, value in step.values.items():
            sim.set(name, value)
    elif isinstance(step, TickStep):
        sim.tick(step.count)
    elif isinstance(step, ExpectStep):
        sim.eval()
        result = sim.expect(step.item.signal, step.item.value, step.item.message)
        result["step"] = index
        checks.append(result)
    elif isinstance(step, ExpectAllStep):
        sim.eval()
        for item in step.items:
            result = sim.expect(item.signal, item.value, item.message)
            result["step"] = index
            checks.append(result)
    elif isinstance(step, TableStep):
        for row in step.rows:
            for name, value in zip(step.columns, row):
                sim.set(name, value)
            sim.tick(1)
    elif isinstance(step, MemoryModelStep):
        _run_memory_model_step(sim, step, index, checks)
    else:
        raise TypeError(f"unknown step node: {step!r}")


def _run_memory_model_step(sim: Simulator, step: MemoryModelStep, index: int, checks: list[dict]) -> None:
    memory = dict(step.words)
    transactions = 0
    writes = 0
    for _ in range(step.cycles):
        sim.eval()
        mem_valid = sim.get("mem_valid")
        mem_ready = sim.get("mem_ready")
        sim.set("mem_ready", 0)
        if mem_valid and not mem_ready:
            addr = sim.get("mem_addr")
            if addr < step.max_bytes:
                word_index = addr >> 2
                wstrb = sim.get("mem_wstrb")
                wdata = sim.get("mem_wdata")
                rdata = memory.get(word_index, 0)
                if wstrb:
                    current = rdata
                    for byte_index in range(4):
                        if (wstrb >> byte_index) & 1:
                            byte_value = (wdata >> (8 * byte_index)) & 0xFF
                            current = (current & ~(0xFF << (8 * byte_index))) | (byte_value << (8 * byte_index))
                    memory[word_index] = current & 0xFFFFFFFF
                    writes += 1
                sim.set("mem_rdata", rdata)
                sim.set("mem_ready", 1)
                transactions += 1
        sim.tick(1)
    checks.append(
        {
            "step": index,
            "cycle": sim.waveform()[-1]["cycle"],
            "signal": "memory_model.transactions",
            "expected": ">0",
            "actual": transactions,
            "passed": transactions > 0,
            "message": f"writes={writes}",
        }
    )


def run_scenario(rtl_source: str, scenario: Scenario | dict, top: str | None = None) -> RunResult:
    """RTLソースとシナリオを受け取り、Simulatorを駆動して結果(合否・波形)を返す。"""
    if isinstance(scenario, dict):
        scenario = parse_scenario(scenario)

    sim = Simulator()
    sim.load(rtl_source, top=scenario.top or top)

    checks: list[dict] = []
    for index, step in enumerate(scenario.steps):
        _run_step(sim, step, index, checks)

    passed = all(check["passed"] for check in checks) if checks else True
    return RunResult(
        passed=passed,
        checks=checks,
        waveform=sim.waveform(),
        pre_edge_waveform=sim.pre_edge_waveform(),
        simulator=sim,
    )


def run_scenario_file(
    rtl_path: str | Path | Sequence[str | Path],
    scenario_path: str | Path,
    top: str | None = None,
) -> RunResult:
    """1つ以上のRTLファイルとシナリオを読み込んで`run_scenario`を実行する。"""
    paths = [rtl_path] if isinstance(rtl_path, (str, Path)) else list(rtl_path)
    if not paths:
        raise ValueError("RTLファイルが1つ以上必要です")
    rtl_source = "\n".join(Path(path).read_text(encoding="utf-8") for path in paths)
    scenario_data = json.loads(Path(scenario_path).read_text(encoding="utf-8"))
    return run_scenario(rtl_source, scenario_data, top=top)


@dataclass
class ManifestEntry:
    rtl: str
    scenario: str
    top: str | None
    result: RunResult


def run_manifest(manifest_path: str | Path, base_dir: str | Path | None = None) -> list[ManifestEntry]:
    """テストセット定義(manifest.json)の各RTL+シナリオ組をまとめて実行する。

    manifest.json内の`rtl`/`scenario`パスは`base_dir`（省略時はmanifestファイルの
    親ディレクトリのさらに親、すなわちリポジトリルート）からの相対パスとして解決する。
    """
    manifest_path = Path(manifest_path)
    base = Path(base_dir) if base_dir is not None else manifest_path.parent.parent
    entries = json.loads(manifest_path.read_text(encoding="utf-8"))

    results: list[ManifestEntry] = []
    for entry in entries:
        result = run_scenario_file(base / entry["rtl"], base / entry["scenario"], top=entry.get("top"))
        results.append(ManifestEntry(rtl=entry["rtl"], scenario=entry["scenario"], top=entry.get("top"), result=result))
    return results
