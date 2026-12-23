"""テキスト表形式 (ASCII波形) パーサー。"""
from __future__ import annotations

import math
from pathlib import Path
from .base import Signal, WaveformData


class TextWaveformParser:
    """テキスト形式 (cycle | 0 1 2 ... / signal | val0 val1 ...) をパースするパーサー。"""

    def __init__(self) -> None:
        pass

    def parse_file(self, filepath: str | Path) -> WaveformData:
        with open(filepath, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
        return self.parse_string(content, title=Path(filepath).name)

    def parse_string(self, content: str, title: str = "") -> WaveformData:
        lines = [line.strip() for line in content.strip().splitlines() if line.strip()]
        if not lines:
            return WaveformData(title=title)

        # サイクルヘッダー行の検出
        # 例: "cycle  | 0  1  2  3  4" or "time | 0 10 20 30"
        cycles: list[int] = []
        signal_rows: list[tuple[str, list[str]]] = []

        for line in lines:
            # 区切り線 (----) はスキップ
            if set(line.replace(" ", "").replace("+", "").replace("|", "")) == {"-"}:
                continue

            if "|" in line:
                parts = [p.strip() for p in line.split("|", 1)]
                header = parts[0]
                values_str = parts[1]
                values = values_str.split()
            else:
                # パイプがない場合 (空白/タブ区切り)
                parts = line.split()
                if not parts:
                    continue
                header = parts[0]
                values = parts[1:]

            header_lower = header.lower()
            if header_lower in ("cycle", "cycles", "time", "t", "step", "timestamp"):
                # サイクル番号行
                try:
                    cycles = [int(v) for v in values]
                except ValueError:
                    cycles = list(range(len(values)))
            else:
                # 信号データ行
                signal_rows.append((header, values))

        if not signal_rows:
            return WaveformData(title=title)

        # サイクルが明示されていなかった場合、最大値数から 0, 1, 2, ... を生成
        max_vals_len = max(len(vals) for _, vals in signal_rows) if signal_rows else 0
        if not cycles or len(cycles) != max_vals_len:
            cycles = list(range(max_vals_len))

        signals: list[Signal] = []

        for name, vals in signal_rows:
            # 各信号のビット幅を推定
            width = self._infer_signal_width(vals)
            sig = Signal(name=name, width=width, var_type="wire")

            # 変化点のみを記録するか、全サイクルを記録
            last_val = None
            for i, val in enumerate(vals):
                if i >= len(cycles):
                    break
                t = cycles[i]
                if val != last_val:
                    sig.add_change(t, val)
                    last_val = val

            signals.append(sig)

        return WaveformData(
            timescale="1cycle",
            signals=signals,
            title=title or "ASCII Waveform",
        )

    def _infer_signal_width(self, values: list[str]) -> int:
        """値のリストから信号のビット幅 (bit width) を推定する。"""
        max_int = 0
        all_bits = True
        max_bin_len = 1

        for v in values:
            v_clean = v.strip().lower()
            if v_clean in ("x", "z", "?"):
                continue

            # 2進数表記 (例: 0010, b1010)
            if v_clean.startswith("b"):
                v_clean = v_clean[1:]
            if v_clean.startswith("0b"):
                v_clean = v_clean[2:]

            if all(c in "01" for c in v_clean) and len(v_clean) > 1:
                max_bin_len = max(max_bin_len, len(v_clean))
                try:
                    max_int = max(max_int, int(v_clean, 2))
                except ValueError:
                    pass
                continue

            # 16進数表記 (例: 0x10, h10)
            if v_clean.startswith("0x") or v_clean.startswith("h"):
                hex_str = v_clean.replace("0x", "").replace("h", "")
                try:
                    num = int(hex_str, 16)
                    max_int = max(max_int, num)
                    all_bits = False
                except ValueError:
                    pass
                continue

            # 10進数整数
            try:
                num = int(v_clean)
                if num > 1:
                    all_bits = False
                max_int = max(max_int, num)
            except ValueError:
                all_bits = False

        if max_bin_len > 1:
            return max_bin_len
        if all_bits and max_int <= 1:
            return 1
        if max_int <= 1:
            return 1
        # 最大値を表現する最小ビット幅 (4, 8, 16, 32 などの標準幅か、最小ビット幅)
        bits = max_int.bit_length()
        # 扱いやすいように 4, 8, 16, 32 等に丸めるかそのままでOK
        return max(1, bits)
