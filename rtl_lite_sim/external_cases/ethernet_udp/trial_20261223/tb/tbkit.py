"""Python テストベンチの共通部品。

- Bench: Simulator を包み、tick ごとに入力ベクトルを記録する。記録から CLI 再現用のシナリオ JSON（table ステップ）を作る。
- wavejson_from_waveform: rtl_lite_sim の波形（変化差分）から WaveDrom の WaveJSON を作る（R1 用。R2 で本体へ移す）。
"""
from __future__ import annotations

from pathlib import Path

from rtlsim import Simulator


class Bench:
    def __init__(self, source: str, top: str) -> None:
        self.sim = Simulator()
        self.sim.load(source, top=top)
        self.top = top
        info = self.sim.signal_info()
        self.input_names = [name for name, item in info.items() if item["kind"] == "input"]
        self.current = {name: 0 for name in self.input_names}
        self.rows: list[dict[str, int]] = []
        self.cycle = 0

    def set(self, **values: int) -> None:
        for name, value in values.items():
            self.sim.set(name, value)
            self.current[name] = self.sim.get(name)

    def peek(self, name: str) -> int:
        """エッジ直前の値（入力を設定した後の組み合わせ評価）を返す。"""
        self.sim.eval()
        return self.sim.get(name)

    def get(self, name: str) -> int:
        return self.sim.get(name)

    def tick(self, count: int = 1) -> None:
        for _ in range(count):
            self.rows.append(dict(self.current))
            self.sim.tick(1)
            self.cycle += 1

    def scenario(self, description: str, expect_signals: list[str]) -> dict:
        """記録した入力列を、rtlsim run で同じ波形を再現できるシナリオ JSON にする。

        expect_signals の期待値は、最後の tick 直後の値（波形の最終行）とする。
        """
        varying = [n for n in self.input_names if len({row[n] for row in self.rows}) > 1]
        constant = {n: self.rows[0][n] for n in self.input_names if n not in varying} if self.rows else {}
        steps: list[dict] = []
        constant = {n: v for n, v in constant.items() if v != 0}
        if constant:
            steps.append({"set": {n: _literal(v) for n, v in constant.items()}})
        if varying:
            steps.append({"table": {"columns": varying, "rows": [[row[n] for n in varying] for row in self.rows]}})
        else:
            steps.append({"tick": len(self.rows)})
        if expect_signals:
            final = full_rows(self.sim.waveform(), self.cycle)[self.cycle]
            steps.append({"expect_all": [{"signal": n, "value": _literal(final[n])} for n in expect_signals]})
        return {"top": self.top, "description": description, "steps": steps}


def _literal(value: int) -> int | str:
    return value if value < (1 << 16) else f"0x{value:x}"


def full_rows(waveform: list[dict], until: int | None = None) -> dict[int, dict[str, int]]:
    """変化差分の波形を、サイクルごとの全信号値に戻す。until まで最後の値を延長する。"""
    rows: dict[int, dict[str, int]] = {}
    state: dict[str, int] = {}
    last_cycle = 0
    for entry in waveform:
        for cycle in range(last_cycle + 1, entry["cycle"]):
            rows[cycle] = dict(state)
        state.update(entry["changes"])
        rows[entry["cycle"]] = dict(state)
        last_cycle = entry["cycle"]
    for cycle in range(last_cycle + 1, (until or last_cycle) + 1):
        rows[cycle] = dict(state)
    return rows


def wavejson_periods(sim: Simulator, signals: list[str | tuple[str, str]], start: int, end: int, title: str,
                     labels: dict[str, dict[int, str]] | None = None, hscale: int = 1) -> dict:
    """周期 start..end を WaveJSON にする（R1 用の自作変換。R2 で本体の export_wavejson へ移す）。

    周期 n はエッジ n とエッジ n+1 の間で、値は「エッジ n+1 の直前」（pre_edge_waveform の cycle n+1）を使う。
    こうすると、エッジ n+1 で取り込まれる入力と、エッジ n で更新されたレジスタが同じ列に並ぶ。
    1 ビットは 0/1、多ビットは 16 進ラベル付きのバスにする。signals の要素は信号名、または (表示名, 信号名)。
    """
    rows = full_rows(sim.pre_edge_waveform(), end + 1)
    lanes: list[dict] = [{"name": "clk", "wave": "p" + "." * (end - start)}]
    for item in signals:
        shown, name = (item, item) if isinstance(item, str) else item
        width = sim.width_of(name)
        wave = []
        data = []
        previous = None
        for period in range(start, end + 1):
            value = rows[period + 1][name]
            if value == previous:
                wave.append(".")
            elif width == 1:
                wave.append(str(value))
            else:
                wave.append("=")
                text = (labels or {}).get(name, {}).get(value)
                data.append(text if text is not None else f"{value:x}")
            previous = value
        lane = {"name": shown, "wave": "".join(wave)}
        if data:
            lane["data"] = data
        lanes.append(lane)
    return {"signal": lanes, "head": {"text": title, "tick": start},
            "foot": {"text": "列 n = エッジ n の後の 1 周期（tick 番号）。バスは 16 進"},
            "config": {"hscale": hscale}}


def write_vcd(sim: Simulator, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(sim.export_vcd(), encoding="utf-8")
