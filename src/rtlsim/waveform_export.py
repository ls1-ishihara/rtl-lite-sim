"""rtl_lite_sim フェーズ8: 波形ログをVCD/ASCIIテキストへ変換するエクスポータ。"""
from __future__ import annotations

_ID_BASE = 94
_ID_START = 33  # '!'


def _make_id(index: int) -> str:
    """VCD識別子(印字可能ASCII '!'〜'~')をindexから一意に生成する。"""
    digits: list[str] = []
    n = index
    while True:
        n, rem = divmod(n, _ID_BASE)
        digits.append(chr(_ID_START + rem))
        if n == 0:
            break
    return "".join(reversed(digits))


def to_vcd(widths: dict[str, int], waveform: list[dict], timescale: str = "1ns") -> str:
    """波形ログ(サイクルごとの変化差分)をVCD(Value Change Dump)形式の文字列へ変換する。"""
    if not waveform:
        raise ValueError("波形ログが空です")

    names = sorted(widths.keys())
    ids = {name: _make_id(i) for i, name in enumerate(names)}

    def emit_value(name: str, value: int) -> str:
        width = widths[name]
        if width == 1:
            return f"{value & 1}{ids[name]}"
        bits = format(value & ((1 << width) - 1), f"0{width}b")
        return f"b{bits} {ids[name]}"

    lines: list[str] = [f"$timescale {timescale} $end", "$scope module top $end"]
    for name in names:
        lines.append(f"$var wire {widths[name]} {ids[name]} {name} $end")
    lines.append("$upscope $end")
    lines.append("$enddefinitions $end")

    first, *rest = waveform
    lines.append(f"#{first['cycle']}")
    lines.append("$dumpvars")
    for name, value in sorted(first["changes"].items()):
        lines.append(emit_value(name, value))
    lines.append("$end")

    for entry in rest:
        lines.append(f"#{entry['cycle']}")
        for name, value in sorted(entry["changes"].items()):
            lines.append(emit_value(name, value))

    return "\n".join(lines) + "\n"


def to_ascii_waveform(widths: dict[str, int], waveform: list[dict], signals: list[str] | None = None) -> str:
    """波形ログをテキスト表形式（信号x サイクル）へ変換する。追加ツール無しで確認する用途。"""
    if not waveform:
        raise ValueError("波形ログが空です")

    names = signals if signals is not None else sorted(widths.keys())

    current: dict[str, int] = {}
    snapshots: list[tuple[int, dict[str, int]]] = []
    for entry in waveform:
        current.update(entry["changes"])
        snapshots.append((entry["cycle"], dict(current)))

    columns = [str(cycle) for cycle, _ in snapshots]
    name_width = max([len("cycle")] + [len(name) for name in names])
    col_widths = [max(len(col), 1) for col in columns]

    def format_row(label: str, values: list[str]) -> str:
        cells = "  ".join(v.rjust(w) for v, w in zip(values, col_widths))
        return f"{label.ljust(name_width)} | {cells}"

    lines = [format_row("cycle", columns)]
    lines.append("-" * len(lines[0]))
    for name in names:
        row_values = [str(snapshot.get(name, "")) for _, snapshot in snapshots]
        lines.append(format_row(name, row_values))

    return "\n".join(lines) + "\n"
