"""R1 用の前処理シム。現行 rtl_lite_sim が受け付けない記法を、行番号を保ったまま書き換える。

変換はそれぞれ名前を持ち、書き換えた行番号を返す。run_round1.py はエラーが出た行に効く変換だけを
順に当てて、次のエラーを切り分ける。意味を変える変換（非同期リセットの同期化）は note に明記する。
"""
from __future__ import annotations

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


def _sub(pattern: re.Pattern, repl, text: str) -> tuple[str, list[int]]:
    lines: list[int] = []

    def wrapper(match: re.Match) -> str:
        lines.append(_line_of(text, match.start()))
        return repl(match) if callable(repl) else match.expand(repl)

    return pattern.sub(wrapper, text), sorted(set(lines))


_ASYNC = re.compile(
    r"always\s*@\s*\(\s*(posedge|negedge)\s+(\w+)\s*(?:or|,)\s*(?:posedge|negedge)\s+\w+\s*\)"
)


def async_to_sync(text: str) -> tuple[str, list[int]]:
    return _sub(_ASYNC, lambda m: f"always @({m.group(1)} {m.group(2)})", text)


_STAR_PAREN = re.compile(r"@\s*\(\s*\*\s*\)")


def star_paren(text: str) -> tuple[str, list[int]]:
    return _sub(_STAR_PAREN, lambda m: "@*", text)


_LOCALPARAM = re.compile(r"\blocalparam\b([^;]*);", re.S)


def split_param_list(text: str) -> tuple[str, list[int]]:
    """`localparam A = 1, B = 2;` を `localparam A = 1; localparam B = 2;` にする（改行は保つ）。

    モジュール見出しの `#(parameter A = .., parameter B = ..)` は正しい ANSI 形式なので触らない。
    """

    def repl(match: re.Match) -> str:
        depth = 0
        out = []
        for ch in match.group(1):
            if ch in "({[":
                depth += 1
            elif ch in ")}]":
                depth -= 1
            out.append("; localparam" if ch == "," and depth == 0 else ch)
        return f"localparam{''.join(out)};"

    result = _LOCALPARAM.sub(repl, text)
    changed = [i + 1 for i, (a, b) in enumerate(zip(text.split("\n"), result.split("\n"))) if a != b]
    return result, changed


_EMPTY_STMT = re.compile(r"(\bdefault\s*:\s*);")


def empty_statement(text: str) -> tuple[str, list[int]]:
    return _sub(_EMPTY_STMT, lambda m: f"{m.group(1)}begin end", text)


_TRAILING_BACKSLASH = re.compile(r"^(?![ \t]*`)([^\n]*?)\\[ \t]*(\r?)$", re.M)


def trailing_backslash(text: str) -> tuple[str, list[int]]:
    return _sub(_TRAILING_BACKSLASH, lambda m: m.group(1) + m.group(2), text)


_DECL = re.compile(r"^[ \t]*(input|output|inout)\b([^;]*);", re.M)
_REG = re.compile(r"^[ \t]*reg\b[ \t]*(\[[^\]]*\])?[ \t]*(\w+)[ \t]*;", re.M)


def non_ansi_ports(text: str) -> tuple[str, list[int]]:
    """`module m (a, b); input a; output [3:0] b; reg [3:0] b;` を ANSI 見出しへ畳む（行数は保つ）。"""
    header = re.search(r"\bmodule\s+(\w+)\s*\(([^()]*)\)\s*;", text)
    if header is None:
        return text, []
    names = [name.strip() for name in header.group(2).split(",") if name.strip()]
    decls: dict[str, str] = {}
    body_start = header.end()
    end = text.find("endmodule", body_start)
    body = text[body_start:end]
    for match in _DECL.finditer(body):
        direction, rest = match.group(1), match.group(2).strip()
        rng = ""
        if rest.startswith("["):
            rng = rest[: rest.index("]") + 1]
            rest = rest[rest.index("]") + 1:]
        for name in (n.strip() for n in rest.split(",")):
            decls[name] = f"{direction} {rng}".strip()
    if not names or any(name not in decls for name in names):
        return text, []
    regs = {m.group(2) for m in _REG.finditer(body) if m.group(2) in decls}
    ports = []
    for name in names:
        kind = decls[name]
        if name in regs:
            direction, _, rng = kind.partition(" ")
            kind = f"{direction} reg {rng}".strip()
        ports.append(f"{kind} {name}")
    lines = [_line_of(text, header.start())]

    def blank(match: re.Match) -> str:
        lines.append(_line_of(text, body_start + match.start()))
        return re.sub(r"[^\n]", " ", match.group(0))

    new_body = _DECL.sub(blank, body)
    new_body = _REG.sub(lambda m: blank(m) if m.group(2) in regs else m.group(0), new_body)
    new_header = f"module {header.group(1)} ({', '.join(ports)});"
    result = text[: header.start()] + new_header + text[header.end():body_start] + new_body + text[end:]
    return result, sorted(set(lines))


TRANSFORMS: list[Transform] = [
    Transform("async_to_sync", "H1", "非同期リセットを同期リセットへ変える（意味が変わる。リセットを複数サイクル保持すれば解除後は同じ）", async_to_sync),
    Transform("star_paren", "H2", "`@ (*)` を `@*` へ置き換える（意味は同じ）", star_paren),
    Transform("non_ansi_ports", "H3", "非 ANSI のポート宣言を ANSI 見出しへ畳む（意味は同じ）", non_ansi_ports),
    Transform("split_param_list", "H4", "パラメータの列挙を 1 宣言ずつに分ける（意味は同じ）", split_param_list),
    Transform("empty_statement", "H5", "空文 `default: ;` を `default: begin end` にする（意味は同じ）", empty_statement),
    Transform("trailing_backslash", "H6", "マクロ外の行末 `\\` を削る（意味は同じ。Quartus は受け付ける）", trailing_backslash),
]
BY_NAME = {t.name: t for t in TRANSFORMS}


def decode_source(data: bytes) -> tuple[str, str]:
    """UTF-8 で読めなければ GB18030（GB2312 の上位互換）で読む。H7 用。"""
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return data.decode("gb18030"), "gb18030"


def apply_all(text: str, names: list[str] | None = None) -> tuple[str, dict[str, list[int]]]:
    applied: dict[str, list[int]] = {}
    for transform in TRANSFORMS:
        if names is not None and transform.name not in names:
            continue
        text, lines = transform.apply(text)
        if lines:
            applied[transform.name] = lines
    return text, applied
