"""VCD (Value Change Dump) フォーマットパーサー。"""
from __future__ import annotations

import re
from pathlib import Path
from .base import Signal, WaveformData


class VCDParser:
    """VCDファイルをパースして WaveformData オブジェクトを生成するパーサー。"""

    def __init__(self) -> None:
        pass

    def parse_file(self, filepath: str | Path) -> WaveformData:
        with open(filepath, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
        return self.parse_string(content, title=Path(filepath).name)

    def parse_string(self, content: str, title: str = "") -> WaveformData:
        # トークン分割 (空白区切り)
        tokens = content.split()
        if not tokens:
            return WaveformData(title=title)

        timescale = "1ns"
        signals_by_id: dict[str, Signal] = {}
        ordered_signals: list[Signal] = []
        scope_stack: list[str] = []

        idx = 0
        n_tokens = len(tokens)

        # 1. ヘッダー定義セクションのパース ($enddefinitions まで)
        while idx < n_tokens:
            token = tokens[idx]
            if token == "$timescale":
                ts_tokens = []
                idx += 1
                while idx < n_tokens and tokens[idx] != "$end":
                    ts_tokens.append(tokens[idx])
                    idx += 1
                timescale = "".join(ts_tokens)
            elif token == "$scope":
                # $scope module top $end
                idx += 1
                if idx < n_tokens and tokens[idx] != "$end":
                    # scope type (e.g., module)
                    idx += 1
                    if idx < n_tokens and tokens[idx] != "$end":
                        scope_stack.append(tokens[idx])
                # advance to $end
                while idx < n_tokens and tokens[idx] != "$end":
                    idx += 1
            elif token == "$upscope":
                if scope_stack:
                    scope_stack.pop()
                while idx < n_tokens and tokens[idx] != "$end":
                    idx += 1
            elif token == "$var":
                # $var wire 4 " count $end または $var wire 1 ! clk $end
                # format: $var <var_type> <size> <id> <name> [bit] $end
                idx += 1
                var_type = tokens[idx] if idx < n_tokens else "wire"
                idx += 1
                try:
                    size = int(tokens[idx]) if idx < n_tokens else 1
                except ValueError:
                    size = 1
                idx += 1
                var_id = tokens[idx] if idx < n_tokens else ""
                idx += 1
                var_name = tokens[idx] if idx < n_tokens else ""

                # 追加のビット範囲等があれば結合
                idx += 1
                extra_parts = []
                while idx < n_tokens and tokens[idx] != "$end":
                    extra_parts.append(tokens[idx])
                    idx += 1
                if extra_parts:
                    var_name = f"{var_name}{''.join(extra_parts)}"

                # フル階層名 (もしスコープがあれば)
                # ただし単一トップモジュールの場合はシンプルに保つ
                if scope_stack:
                    full_scope = ".".join(scope_stack)
                    full_name = f"{full_scope}.{var_name}" if len(scope_stack) > 1 else var_name
                else:
                    full_name = var_name

                sig = Signal(name=full_name, width=size, var_type=var_type)
                signals_by_id[var_id] = sig
                ordered_signals.append(sig)
            elif token == "$enddefinitions":
                while idx < n_tokens and tokens[idx] != "$end":
                    idx += 1
                idx += 1
                break
            idx += 1

        # 2. 値ダンプセクションのパース
        current_time = 0
        in_dumpvars = False

        while idx < n_tokens:
            token = tokens[idx]

            if token.startswith("#"):
                try:
                    current_time = int(token[1:])
                except ValueError:
                    pass
            elif token in ("$dumpvars", "$dumpall", "$dumpon"):
                in_dumpvars = True
            elif token == "$end":
                in_dumpvars = False
            elif token.startswith("$"):
                # その他のディレクティブを $end までスキップ
                while idx < n_tokens and tokens[idx] != "$end":
                    idx += 1
            elif token.startswith("b") or token.startswith("B"):
                # ベクトル値: b0001 "
                val = token[1:]
                idx += 1
                if idx < n_tokens:
                    var_id = tokens[idx]
                    if var_id in signals_by_id:
                        signals_by_id[var_id].add_change(current_time, val)
            elif token.startswith("r") or token.startswith("R"):
                # 実数値: r1.234 "
                val = token[1:]
                idx += 1
                if idx < n_tokens:
                    var_id = tokens[idx]
                    if var_id in signals_by_id:
                        signals_by_id[var_id].add_change(current_time, val)
            else:
                # 1-bit スカラー値: 0! or 1! or x! or z!
                val = token[0]
                var_id = token[1:]
                if var_id in signals_by_id:
                    signals_by_id[var_id].add_change(current_time, val)

            idx += 1

        return WaveformData(
            timescale=timescale,
            signals=ordered_signals,
            title=title or "VCD Waveform",
        )
