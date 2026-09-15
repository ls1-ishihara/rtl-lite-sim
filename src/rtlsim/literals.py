"""rtl_lite_sim: HDLソース・シナリオJSONの両方で使う数値リテラルの共通パーサー。"""
from __future__ import annotations

_BASE_MAP = {"b": 2, "h": 16, "d": 10, "o": 8}


def parse_number_literal(text: str) -> tuple[int, int | None]:
    """HDL形式(`4'b1010`)、C形式(`0x1A`/`0b1010`/`0o17`)、10進を解釈し(値, 幅)を返す。

    幅が定まるのはHDLのサイズ付きリテラルのみで、それ以外は幅Noneを返す。
    """
    text = text.strip()
    if "'" in text:
        size_str, rest = text.split("'", 1)
        base_char = rest[0].lower()
        digits = rest[1:].replace("_", "").replace(" ", "")
        digits = "".join("0" if ch.lower() in {"x", "z"} else ch for ch in digits)
        if base_char not in _BASE_MAP:
            raise ValueError(f"未知の基数指定です: {text}")
        return int(digits, _BASE_MAP[base_char]), int(size_str) if size_str else None
    lowered = text.lower()
    if lowered.startswith("0x"):
        return int(text, 16), None
    if lowered.startswith("0b"):
        return int(text, 2), None
    if lowered.startswith("0o"):
        return int(text, 8), None
    return int(text), None


def resolve_value(value: int | str) -> int:
    """シナリオJSON上の値（int、または各種基数リテラル文字列）をPythonのintへ解決する。"""
    if isinstance(value, bool):
        raise TypeError("真偽値は信号値として使用できません")
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        parsed, _ = parse_number_literal(value)
        return parsed
    raise TypeError(f"信号値として解釈できません: {value!r}")
