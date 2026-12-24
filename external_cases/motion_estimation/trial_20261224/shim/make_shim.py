"""R1 用の前処理シム。現行 rtl_lite_sim が受け付けない記法を、行番号を保ったまま書き換える。

変換はそれぞれ名前と問題番号（M1〜）を持ち、書き換えた行番号を返す。run_round1.py は
エラーが出た行に効く変換だけを順に当てて、次のエラーを切り分ける。
どの変換も、パラメータを上書きしないこの RTL では意味を変えない。
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Callable


@dataclass
class Transform:
    name: str
    issue: str
    note: str
    apply: Callable[[str], tuple[str, list[int]]]


def _line_of(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


def _matching_paren(text: str, open_pos: int) -> int:
    depth = 0
    for pos in range(open_pos, len(text)):
        if text[pos] == "(":
            depth += 1
        elif text[pos] == ")":
            depth -= 1
            if depth == 0:
                return pos
    raise ValueError("括弧が閉じていない")


def _split_top_level(body: str) -> list[str]:
    """`a, f(b, c), d` を最上位のカンマで分ける（空白と改行は各要素に残す）。"""
    parts, depth, start = [], 0, 0
    for pos, ch in enumerate(body):
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append(body[start:pos])
            start = pos + 1
    parts.append(body[start:])
    return parts


_HEADER = re.compile(r"\bmodule\s+\w+\s*#\s*\(")


def header_param_keyword(text: str) -> tuple[str, list[int]]:
    """`#(parameter A = 8, B = 961)` の 2 番目以降に `parameter` を補う（M1）。"""
    match = _HEADER.search(text)
    if match is None:
        return text, []
    open_pos = match.end() - 1
    close_pos = _matching_paren(text, open_pos)
    parts = _split_top_level(text[open_pos + 1:close_pos])
    lines: list[int] = []
    offset = open_pos + 1
    new_parts = []
    for index, part in enumerate(parts):
        stripped = part.lstrip()
        if index > 0 and stripped and not stripped.startswith("parameter"):
            lead = part[: len(part) - len(stripped)]
            lines.append(_line_of(text, offset + len(lead)))
            part = f"{lead}parameter {stripped}"
        new_parts.append(part)
        offset += len(parts[index]) + 1
    return text[: open_pos + 1] + ",".join(new_parts) + text[close_pos:], lines


_PARAM_VALUE = re.compile(r"\b(?:parameter\s+)?(\w+)\s*=\s*(\d+)\s*[,)]")
_CLOG2 = re.compile(r"\$clog2\s*\(\s*(\w+)\s*\)")


def clog2_constant(text: str) -> tuple[str, list[int]]:
    """`$clog2(NAME)` を、ヘッダの既定値から計算した整数に置き換える（M2）。

    この RTL はどのインスタンスもパラメータを上書きしないので、既定値で計算してよい。
    """
    header = _HEADER.search(text)
    values: dict[str, int] = {}
    if header is not None:
        close_pos = _matching_paren(text, header.end() - 1)
        for match in _PARAM_VALUE.finditer(text[header.end() - 1:close_pos + 1]):
            values[match.group(1)] = int(match.group(2))
    lines: list[int] = []

    def repl(match: re.Match) -> str:
        name = match.group(1)
        value = int(name) if name.isdigit() else values.get(name)
        if value is None:
            return match.group(0)
        lines.append(_line_of(text, match.start()))
        return str(max(0, math.ceil(math.log2(value))) if value > 1 else 0)

    return _CLOG2.sub(repl, text), sorted(set(lines))


_INSTANCE = re.compile(r"^[ \t]*(\w+)\s+(\w+)\s*\(", re.M)


def make_positional_to_named(port_orders: dict[str, list[str]]) -> Callable[[str], tuple[str, list[int]]]:
    """位置指定のポート接続を名前付き接続に書き換える変換を作る（M3）。

    空の接続（`a, )` の末尾など）は `.port()`（未接続）にする。改行の位置は保つ。
    """

    def positional_to_named(text: str) -> tuple[str, list[int]]:
        out, cursor, lines = [], 0, []
        for match in _INSTANCE.finditer(text):
            module = match.group(1)
            if module not in port_orders or match.start() < cursor:
                continue
            open_pos = match.end() - 1
            close_pos = _matching_paren(text, open_pos)
            body = text[open_pos + 1:close_pos]
            if body.lstrip().startswith("."):
                continue
            parts = _split_top_level(body)
            ports = port_orders[module]
            if len(parts) > len(ports):
                raise ValueError(f"{module}: 接続数 {len(parts)} がポート数 {len(ports)} より多い")
            named = []
            for port, part in zip(ports, parts):
                stripped = part.strip()
                lead = part[: len(part) - len(part.lstrip())]
                tail = part[len(part.rstrip()):]
                named.append(f"{lead}.{port}({stripped}){tail}")
            out.append(text[cursor:open_pos + 1] + ",".join(named))
            cursor = close_pos
            lines.append(_line_of(text, match.start()))
        out.append(text[cursor:])
        return "".join(out), lines

    return positional_to_named


def port_orders_of(texts: list[str]) -> dict[str, list[str]]:
    """M1/M2 を当てた各ファイルを rtl_lite_sim でパースし、モジュールごとのポート順を得る。

    位置指定接続を含む上位のファイルは、下位のポート順が分かってから M3 を当ててパースする。
    """
    from rtlsim.parser import parse_source

    orders: dict[str, list[str]] = {}
    pending = []
    for text in texts:
        for step in (header_param_keyword, clog2_constant):
            text, _ = step(text)
        pending.append(text)
    while pending:
        progressed = []
        for text in pending:
            try:
                modules = parse_source(make_positional_to_named(orders)(text)[0])
            except Exception:  # noqa: BLE001 - 下位のポート順がまだ揃っていない
                continue
            for name, module in modules.items():
                orders[name] = [port.name for port in module.ports]
            progressed.append(text)
        if not progressed:
            raise ValueError("ポート順を決められないファイルが残った")
        pending = [text for text in pending if text not in progressed]
    return orders


def build_transforms(port_orders: dict[str, list[str]]) -> list[Transform]:
    return [
        Transform("header_param_keyword", "M1",
                  "ヘッダのパラメータ列挙で、2 番目以降の名前に `parameter` を補う（意味は同じ）", header_param_keyword),
        Transform("clog2_constant", "M2",
                  "`$clog2(パラメータ)` を既定値から計算した整数にする（パラメータを上書きしない限り意味は同じ）", clog2_constant),
        Transform("positional_to_named", "M3",
                  "位置指定のポート接続を名前付き接続にする。空の接続は `.port()` にする（意味は同じ）",
                  make_positional_to_named(port_orders)),
    ]


def apply_all(text: str, transforms: list[Transform]) -> tuple[str, dict[str, list[int]]]:
    applied: dict[str, list[int]] = {}
    for transform in transforms:
        text, lines = transform.apply(text)
        if lines:
            applied[transform.name] = lines
    return text, applied
