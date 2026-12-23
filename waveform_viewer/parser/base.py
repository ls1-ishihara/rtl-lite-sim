"""波形データの共通データモデルと定義。"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

RadixType = Literal["hex", "dec", "bin", "oct", "raw"]


@dataclass
class SignalChange:
    """ある時刻における信号値の変化。"""
    time: int
    value: str  # 生の文字列表現 (例: '0', '1', 'z', 'x', '0010', '10')


@dataclass
class Signal:
    """単一の信号 (1ビットまたはバス)。"""
    name: str
    width: int
    var_type: str = "wire"  # wire, reg, logic, etc.
    changes: list[SignalChange] = field(default_factory=list)

    def add_change(self, time: int, value: str) -> None:
        """値変化を時刻順に追加する。同刻の場合は上書き。"""
        value = str(value).strip()
        if self.changes and self.changes[-1].time == time:
            self.changes[-1].value = value
        elif self.changes and self.changes[-1].time > time:
            # 挿入位置を二分探索
            idx = 0
            while idx < len(self.changes) and self.changes[idx].time < time:
                idx += 1
            if idx < len(self.changes) and self.changes[idx].time == time:
                self.changes[idx].value = value
            else:
                self.changes.insert(idx, SignalChange(time=time, value=value))
        else:
            self.changes.append(SignalChange(time=time, value=value))

    def get_value_at(self, time: int) -> str:
        """指定した時刻における信号値を取得する (ホールド動作)。"""
        if not self.changes:
            return "x" if self.width == 1 else "x" * self.width
        if time < self.changes[0].time:
            return "x" if self.width == 1 else "x" * self.width

        # 二分探索で time 以下の最新のインデックスを探す
        left = 0
        right = len(self.changes) - 1
        result_idx = 0
        while left <= right:
            mid = (left + right) // 2
            if self.changes[mid].time <= time:
                result_idx = mid
                left = mid + 1
            else:
                right = mid - 1
        return self.changes[result_idx].value

    def get_next_edge_time(self, current_time: int) -> int | None:
        """current_time より後の次の変化時刻を返す。"""
        for c in self.changes:
            if c.time > current_time:
                return c.time
        return None

    def get_prev_edge_time(self, current_time: int) -> int | None:
        """current_time より前の直近の変化時刻を返す。"""
        for c in reversed(self.changes):
            if c.time < current_time:
                return c.time
        return None

    def format_value(self, value_str: str, radix: RadixType = "hex") -> str:
        """指定の基数(進数)フォーマットに値を変換する。"""
        val_clean = value_str.strip().lower()
        if not val_clean:
            return "0"

        # 不定値/高インピーダンスが含まれる場合
        if "x" in val_clean or "z" in val_clean:
            if self.width == 1:
                return val_clean.upper()
            return val_clean.upper()

        if radix == "raw":
            return val_clean

        # 数値としてパース
        try:
            # 2進数文字列または10進数文字列としてパース
            if all(c in "01" for c in val_clean) and len(val_clean) > 1:
                int_val = int(val_clean, 2)
            else:
                int_val = int(val_clean, 10)
        except ValueError:
            try:
                int_val = int(val_clean, 16)
            except ValueError:
                return val_clean

        if self.width == 1:
            return str(int_val & 1)

        if radix == "hex":
            hex_digits = (self.width + 3) // 4
            return f"0x{int_val:0{hex_digits}X}"
        elif radix == "dec":
            return str(int_val)
        elif radix == "bin":
            return f"{int_val:0{self.width}b}"
        elif radix == "oct":
            oct_digits = (self.width + 2) // 3
            return f"0o{int_val:0{oct_digits}o}"
        return str(int_val)


@dataclass
class WaveformData:
    """波形全体のデータを保持するコンテナ。"""
    timescale: str = "1ns"
    signals: list[Signal] = field(default_factory=list)
    title: str = ""

    @property
    def min_time(self) -> int:
        if not self.signals:
            return 0
        all_times = [s.changes[0].time for s in self.signals if s.changes]
        return min(all_times) if all_times else 0

    @property
    def max_time(self) -> int:
        if not self.signals:
            return 0
        all_times = [s.changes[-1].time for s in self.signals if s.changes]
        return max(all_times) if all_times else 0

    def get_signal_by_name(self, name: str) -> Signal | None:
        for s in self.signals:
            if s.name == name:
                return s
        return None

    def get_all_timestamps(self) -> list[int]:
        """全信号のすべての変化点タイムスタンプのソート済み一意リスト。"""
        times: set[int] = set()
        for s in self.signals:
            for c in s.changes:
                times.add(c.time)
        return sorted(times)
