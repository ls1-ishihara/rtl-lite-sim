"""rtl_lite_sim: HDLソース・シナリオJSONの両方で使う数値リテラルの共通パーサー。"""
from __future__ import annotations

_BASE_MAP = {"b": 2, "h": 16, "d": 10, "o": 8}
_BITS_PER_DIGIT = {"b": 1, "o": 3, "h": 4}


def parse_number_literal(text: str) -> tuple[int, int | None]:
    """HDL形式(`4'b1010`)、C形式(`0x1A`/`0b1010`/`0o17`)、10進を解釈し(値, 幅)を返す。

    幅が定まるのはHDLのサイズ付きリテラルのみで、それ以外は幅Noneを返す。
    x/z/? の桁は2値モデルとして0とみなす。
    """
    text = text.strip()
    if "'" in text:
        size_str, rest = text.split("'", 1)
        rest = rest.lstrip()
        base_char = rest[0].lower()
        digits = "".join(rest[1:].replace("_", "").split())
        digits = "".join("0" if ch.lower() in {"x", "z", "?"} else ch for ch in digits)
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


def parse_number_literal_masks(text: str) -> tuple[int, int | None, int, int]:
    """parse_number_literal に加え、x桁とz/?桁のビット位置をマスクで返す（casez/casex用）。

    戻り値は (値, 幅, xマスク, zマスク)。サイズ付きで左端の桁がx/z/?なら、上位ビットまで拡張する。
    """
    value, width = parse_number_literal(text)
    text = text.strip()
    if "'" not in text:
        return value, width, 0, 0
    rest = text.split("'", 1)[1].lstrip()
    base_char = rest[0].lower()
    digits = "".join(rest[1:].replace("_", "").split()).lower()
    xmask = 0
    zmask = 0
    bits = _BITS_PER_DIGIT.get(base_char)
    if bits is not None:
        digit_mask = (1 << bits) - 1
        for ch in digits:
            xmask <<= bits
            zmask <<= bits
            if ch == "x":
                xmask |= digit_mask
            elif ch in {"z", "?"}:
                zmask |= digit_mask
        total = bits * len(digits)
        if width is not None and digits and total < width:
            extension = ((1 << (width - total)) - 1) << total
            if digits[0] == "x":
                xmask |= extension
            elif digits[0] in {"z", "?"}:
                zmask |= extension
    elif digits and any(ch in {"x", "z", "?"} for ch in digits):
        full = (1 << (width if width is not None else 32)) - 1
        if "x" in digits:
            xmask = full
        else:
            zmask = full
    if width is not None:
        xmask &= (1 << width) - 1
        zmask &= (1 << width) - 1
    return value, width, xmask, zmask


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
