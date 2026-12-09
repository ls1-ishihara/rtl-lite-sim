"""経路A: rtl_lite_sim の文法(grammar.lark)と HdlTransformer を使った構造抽出。

rtl_lite_sim 本体は変更しない。本体が受け付けない構文は、行番号を保ったまま次の前処理シムで
書き換えてから rtl_lite_sim のパーサへ渡す。

S1 マクロ展開   : 値が識別子の object-like `define (例: `PICOSOC_MEM -> picosoc_mem) を展開
S2 接続式の持ち上げ: インスタンス接続 .port(式) の式を `wire __bd_conn__<inst>__<port> = 式;` へ移す
S3 本体スタブ化 : rtl_lite_sim で解析できないモジュールは、ポート宣言だけを残して本体を空白化
S4 パラメータ特殊化: 親インスタンスの #(...) 上書き値をモジュールヘッダの既定値へ書き戻して再解析
                    (rtl_lite_sim は generate をパース時の既定パラメータで評価するため)
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from lark import Lark, Tree
from lark.exceptions import LarkError, UnexpectedInput, VisitError
from rtlsim import parser as rp
from rtlsim.ast_nodes import (
    BinOp,
    BitSelect,
    BlockingAssign,
    CaseStmt,
    Concat,
    ConcatLValue,
    ForStmt,
    IfStmt,
    IndexedPartSelect,
    Instance,
    NonblockingAssign,
    Number,
    PartSelect,
    ReductionOp,
    Replication,
    SignalRef,
    SignedCast,
    Ternary,
    UnaryOp,
    UnsignedCast,
)

CONN_PREFIX = "__bd_conn__"
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")
_COND_DIRECTIVES = ("`ifdef", "`ifndef", "`else", "`elsif", "`endif", "`define", "`undef")
_LARK = Lark(rp._GRAMMAR_PATH.read_text(encoding="utf-8"), parser="lalr", propagate_positions=True)


@dataclass
class SourceSet:
    """複数ファイルを1テキストへ連結し、連結後の行番号から元ファイル・行番号を引けるようにする。"""

    files: list[tuple[str, str]]  # (表示用相対パス, 内容)
    lines: list[str] = field(default_factory=list)
    segments: list[tuple[int, int, str]] = field(default_factory=list)  # (開始行1始まり, 行数, ファイル)

    def __post_init__(self) -> None:
        for rel, text in self.files:
            file_lines = text.splitlines()
            self.segments.append((len(self.lines) + 1, len(file_lines), rel))
            self.lines.extend(file_lines)

    def locate(self, global_line: int) -> tuple[str, int]:
        for start, count, rel in self.segments:
            if start <= global_line < start + count:
                return rel, global_line - start + 1
        return "?", global_line


# ---------------------------------------------------------------- S1: マクロ展開

def expand_object_macros(lines: list[str]) -> tuple[list[str], list[dict]]:
    defines: dict[str, str] = {}
    stack: list[tuple[bool, bool]] = []
    active = True
    out: list[str] = []
    applied: list[dict] = []
    for index, line in enumerate(lines, start=1):
        stripped = line.strip()
        word = stripped.split()[0] if stripped else ""
        if word in ("`ifdef", "`ifndef"):
            name = stripped.split()[1]
            cond = (name in defines) != (word == "`ifndef")
            stack.append((active, cond))
            active = active and cond
        elif word == "`elsif":
            parent, taken = stack[-1]
            cond = (not taken) and stripped.split()[1] in defines
            stack[-1] = (parent, taken or cond)
            active = parent and cond
        elif word == "`else":
            parent, taken = stack[-1]
            stack[-1] = (parent, True)
            active = parent and not taken
        elif word == "`endif":
            active = stack.pop()[0]
        elif word == "`define" and active:
            parts = stripped.split(None, 2)
            if len(parts) >= 2 and "(" not in parts[1]:
                value = parts[2].split("//")[0].strip() if len(parts) > 2 else ""
                defines[parts[1]] = value
        elif word == "`undef" and active:
            defines.pop(stripped.split()[1], None)
        elif active and "`" in line and word not in _COND_DIRECTIVES:
            def substitute(match: re.Match) -> str:
                name = match.group(1)
                value = defines.get(name)
                if value is not None and _IDENT.match(value):
                    applied.append({"line": index, "macro": name, "value": value})
                    return value
                return match.group(0)

            line = re.sub(r"`([A-Za-z_][A-Za-z0-9_]*)", substitute, line)
        out.append(line)
    return out, applied


# ---------------------------------------------------------------- 文字レベル走査の補助

def _skip_trivia(text: str, pos: int) -> int:
    while pos < len(text):
        if text[pos].isspace():
            pos += 1
        elif text.startswith("//", pos):
            end = text.find("\n", pos)
            pos = len(text) if end < 0 else end
        elif text.startswith("/*", pos):
            end = text.find("*/", pos + 2)
            pos = len(text) if end < 0 else end + 2
        else:
            break
    return pos


def _match_paren(text: str, open_pos: int) -> int:
    """text[open_pos] == '(' に対応する ')' の位置を返す（コメント・文字列を考慮）。"""
    depth = 0
    pos = open_pos
    while pos < len(text):
        if text.startswith("//", pos):
            pos = text.find("\n", pos)
            if pos < 0:
                break
            continue
        if text.startswith("/*", pos):
            pos = text.find("*/", pos + 2) + 2
            continue
        ch = text[pos]
        if ch == '"':
            pos = text.find('"', pos + 1) + 1
            continue
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return pos
        pos += 1
    raise ValueError(f"括弧が閉じていません: offset={open_pos}")


def _split_top_level(text: str) -> list[tuple[int, int]]:
    """カンマ区切り(括弧・波括弧の外側)の各要素の (開始, 終了) オフセットを返す。"""
    spans: list[tuple[int, int]] = []
    depth = 0
    start = 0
    pos = 0
    while pos < len(text):
        if text.startswith("//", pos):
            end = text.find("\n", pos)
            pos = len(text) if end < 0 else end
            continue
        if text.startswith("/*", pos):
            pos = text.find("*/", pos + 2) + 2
            continue
        ch = text[pos]
        if ch in "({[":
            depth += 1
        elif ch in ")}]":
            depth -= 1
        elif ch == "," and depth == 0:
            spans.append((start, pos))
            start = pos + 1
        pos += 1
    spans.append((start, len(text)))
    return spans


def _line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def _blank(segment: str) -> str:
    return "".join(ch if ch == "\n" else " " for ch in segment)


def module_spans(text: str) -> dict[str, dict]:
    """module名 -> {start, header_end, end}（すべて連結テキスト上のオフセット）。"""
    spans: dict[str, dict] = {}
    for match in re.finditer(r"(?m)^[ \t]*module\s+([A-Za-z_][A-Za-z0-9_]*)", text):
        pos = _skip_trivia(text, match.end())
        if text.startswith("#", pos):
            pos = _match_paren(text, _skip_trivia(text, pos + 1)) + 1
            pos = _skip_trivia(text, pos)
        if text.startswith("(", pos):
            pos = _match_paren(text, pos) + 1
        header_end = text.find(";", pos) + 1
        end_match = re.compile(r"\bendmodule\b").search(text, header_end)
        spans[match.group(1)] = {"start": match.start(), "header_end": header_end, "end": end_match.start()}
    return spans


# ---------------------------------------------------------------- S2: 接続式の持ち上げ

def lift_connection_expressions(text: str, module_names: set[str]) -> tuple[str, list[dict]]:
    """インスタンス接続の式を中間wireへ移す。行数（各行の行番号）を保つ。"""
    lifted: list[dict] = []
    edits: list[tuple[int, int, str]] = []
    pattern = re.compile(
        r"(?m)^([ \t]*)(" + "|".join(sorted(map(re.escape, module_names), key=len, reverse=True)) + r")\b(?!\s*\()"
    )
    ident = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
    for match in pattern.finditer(text):
        pos = _skip_trivia(text, match.end())
        if text.startswith("#", pos):
            pos = _match_paren(text, _skip_trivia(text, pos + 1)) + 1
            pos = _skip_trivia(text, pos)
        name_match = ident.match(text, pos)
        if not name_match:
            continue
        inst_name = name_match.group(0)
        pos = _skip_trivia(text, name_match.end())
        if not text.startswith("(", pos):
            continue
        close = _match_paren(text, pos)
        decls: list[str] = []
        body = text[pos + 1:close]
        for start, end in _split_top_level(body):
            conn = re.match(r"\s*\.\s*([A-Za-z_][A-Za-z0-9_]*)\s*\(", body[start:end])
            if not conn:
                continue
            open_abs = pos + 1 + start + conn.end() - 1
            close_abs = _match_paren(text, open_abs)
            expr = text[open_abs + 1:close_abs]
            expr_clean = re.sub(r"//[^\n]*|/\*.*?\*/", " ", expr, flags=re.S).strip()
            port = conn.group(1)
            if _IDENT.match(expr_clean) or re.fullmatch(r"[0-9]+", expr_clean):
                continue
            if not expr_clean:
                # 未接続 .port() は rtl_lite_sim の文法に無いので、その接続項目を空白化する
                item_start = pos + 1 + start
                edits.append((item_start, close_abs + 1, _blank(text[item_start:close_abs + 1])))
                lifted.append({"instance": inst_name, "port": port, "expr": "", "line": _line_of(text, open_abs),
                               "kind": "unconnected"})
                continue
            wire = f"{CONN_PREFIX}{inst_name}__{port}"
            joined = " ".join(expr_clean.split())
            decls.append(f"wire {wire} = ({joined}); ")
            edits.append((open_abs + 1, close_abs, wire + "\n" * expr.count("\n")))
            lifted.append({"instance": inst_name, "port": port, "expr": joined, "line": _line_of(text, open_abs),
                           "kind": "lifted"})
        if decls:
            edits.append((match.end(1), match.end(1), "".join(decls)))
    for start, end, replacement in sorted(edits, key=lambda e: (e[0], e[1]), reverse=True):
        text = text[:start] + replacement + text[end:]
    return text, lifted


# ---------------------------------------------------------------- S3: 本体スタブ化

def stub_module_body(text: str, name: str) -> str:
    span = module_spans(text)[name]
    body = text[span["header_end"]:span["end"]]
    kept = "\n".join(
        line if line.strip().split()[:1] and line.strip().split()[0] in _COND_DIRECTIVES else _blank(line)
        for line in body.split("\n")
    )
    return text[:span["header_end"]] + kept + text[span["end"]:]


# ---------------------------------------------------------------- S4: パラメータ特殊化

def specialize_parameters(text: str, module: str, values: dict[str, int]) -> tuple[str, list[dict]]:
    applied: list[dict] = []
    for name, value in values.items():
        span = module_spans(text)[module]
        region = text[span["start"]:span["end"]]
        pattern = re.compile(
            r"(parameter\s*(?:\[[^\]]*\]\s*)?(?:integer\s+)?" + re.escape(name) + r"\s*=\s*)([^,;\n]+?)(\s*(?:,|;|\n))"
        )
        new_region, count = pattern.subn(lambda m: m.group(1) + str(value) + m.group(3), region, count=1)
        text = text[:span["start"]] + new_region + text[span["end"]:]
        applied.append({"parameter": name, "value": value, "applied": bool(count)})
    return text, applied


# ---------------------------------------------------------------- 解析（S3を適応的に適用）

class ParseFailure(Exception):
    def __init__(self, message: str, global_line: int | None) -> None:
        super().__init__(message)
        self.global_line = global_line


def _parse(text: str):
    try:
        tree = _LARK.parse(rp.preprocess_source(text))
    except UnexpectedInput as exc:
        raise ParseFailure(f"{type(exc).__name__}: {str(exc).splitlines()[0]}", getattr(exc, "line", None)) from exc
    try:
        modules = rp.HdlTransformer().transform(tree)
    except VisitError as exc:
        meta = getattr(exc.obj, "meta", None)
        line = getattr(meta, "line", None) if meta is not None and not getattr(meta, "empty", True) else None
        raise ParseFailure(f"{type(exc.orig_exc).__name__}: {exc.orig_exc}", line) from exc
    except LarkError as exc:
        raise ParseFailure(f"{type(exc).__name__}: {exc}", None) from exc
    return tree, modules


def parse_with_shims(sources: SourceSet, must_parse: set[str], specialize: dict[str, dict[str, int]] | None = None,
                     use_shims: bool = True, max_stubs: int = 10) -> dict:
    """S1→(S4)→S2→rtl_lite_sim解析→失敗したモジュールをS3でスタブ化して再試行。"""
    log: list[dict] = []
    lines = list(sources.lines)
    lifted: list[dict] = []
    if use_shims:
        lines, macros = expand_object_macros(lines)
        if macros:
            log.append({"shim": "S1", "action": "macro_expand", "count": len(macros),
                        "items": [{"where": "%s:%d" % sources.locate(m["line"]), "macro": m["macro"],
                                   "value": m["value"]} for m in macros]})
    text = "\n".join(lines) + "\n"
    if use_shims:
        for module, values in (specialize or {}).items():
            text, applied = specialize_parameters(text, module, values)
            log.append({"shim": "S4", "action": "specialize_parameters", "module": module, "items": applied})
        text, lifted = lift_connection_expressions(text, set(module_spans(text)))
        for item in lifted:
            item["where"] = "%s:%d" % sources.locate(item["line"])
        if lifted:
            log.append({"shim": "S2", "action": "lift_connection_expressions", "count": len(lifted),
                        "items": [{k: v for k, v in item.items() if k != "line"} for item in lifted]})
    stubbed: list[str] = []
    for _ in range(max_stubs + 1):
        try:
            tree, modules = _parse(text)
            break
        except ParseFailure as exc:
            where = "%s:%s" % (sources.locate(exc.global_line) if exc.global_line else ("?", "?"))
            failing = None
            if exc.global_line:
                offset = sum(len(line) + 1 for line in text.split("\n")[: exc.global_line - 1])
                for name, span in module_spans(text).items():
                    if span["start"] <= offset <= span["end"]:
                        failing = name
            entry = {"shim": "S3", "error": str(exc), "where": where, "module": failing}
            if not use_shims or failing is None or failing in must_parse or failing in stubbed:
                entry["action"] = "give_up"
                log.append(entry)
                return {"ok": False, "error": str(exc), "where": where, "module": failing,
                        "log": log, "stubbed": stubbed, "lifted": lifted}
            entry["action"] = "stub_module_body"
            log.append(entry)
            text = stub_module_body(text, failing)
            stubbed.append(failing)
    return {"ok": True, "tree": tree, "modules": modules, "log": log, "stubbed": stubbed, "lifted": lifted}


# ---------------------------------------------------------------- 読み書き集合

def expr_refs(expr, out: set[str]) -> set[str]:
    if isinstance(expr, SignalRef):
        out.add(expr.name)
    elif isinstance(expr, BinOp):
        expr_refs(expr.left, out)
        expr_refs(expr.right, out)
    elif isinstance(expr, (UnaryOp, ReductionOp, SignedCast, UnsignedCast)):
        expr_refs(expr.operand, out)
    elif isinstance(expr, Ternary):
        expr_refs(expr.cond, out)
        expr_refs(expr.then_expr, out)
        expr_refs(expr.else_expr, out)
    elif isinstance(expr, Concat):
        for part in expr.parts:
            expr_refs(part, out)
    elif isinstance(expr, Replication):
        expr_refs(expr.count, out)
        for part in expr.parts:
            expr_refs(part, out)
    elif isinstance(expr, BitSelect):
        expr_refs(expr.base, out)
        expr_refs(expr.index, out)
    elif isinstance(expr, PartSelect):
        expr_refs(expr.base, out)
    elif isinstance(expr, IndexedPartSelect):
        expr_refs(expr.base, out)
        expr_refs(expr.index, out)
        expr_refs(expr.width, out)
    return out


def is_wiring(expr) -> bool:
    """演算を含まない純配線（識別子・定数添字の選択・連結・定数）か。"""
    if isinstance(expr, (SignalRef, Number)):
        return True
    if isinstance(expr, BitSelect):
        return is_wiring(expr.base) and isinstance(expr.index, Number)
    if isinstance(expr, PartSelect):
        return is_wiring(expr.base)
    if isinstance(expr, IndexedPartSelect):
        return is_wiring(expr.base) and isinstance(expr.index, Number)
    if isinstance(expr, Concat):
        return all(is_wiring(part) for part in expr.parts)
    if isinstance(expr, Replication):
        return isinstance(expr.count, Number) and all(is_wiring(part) for part in expr.parts)
    if isinstance(expr, (SignedCast, UnsignedCast)):
        return is_wiring(expr.operand)
    return False


def _lhs_rw(target, reads: set[str], writes: set[str]) -> None:
    if isinstance(target, ConcatLValue):
        for part in target.parts:
            _lhs_rw(part, reads, writes)
        return
    writes.add(target.name)
    for index in target.indexes:
        if isinstance(index, tuple):
            for item in index[1:]:
                if not isinstance(item, str):
                    expr_refs(item, reads)
        else:
            expr_refs(index, reads)


def stmts_rw(stmts, reads: set[str], writes: set[str]) -> None:
    for stmt in stmts:
        if isinstance(stmt, (NonblockingAssign, BlockingAssign)):
            _lhs_rw(stmt.target, reads, writes)
            expr_refs(stmt.expr, reads)
        elif isinstance(stmt, IfStmt):
            expr_refs(stmt.cond, reads)
            stmts_rw(stmt.then_stmts, reads, writes)
            stmts_rw(stmt.else_stmts, reads, writes)
        elif isinstance(stmt, CaseStmt):
            expr_refs(stmt.selector, reads)
            for item in stmt.items:
                for value in item.values or []:
                    expr_refs(value, reads)
                stmts_rw(item.stmts, reads, writes)
        elif isinstance(stmt, ForStmt):
            stmts_rw([stmt.init, stmt.update], reads, writes)
            expr_refs(stmt.cond, reads)
            stmts_rw(stmt.body, reads, writes)


# ---------------------------------------------------------------- スコープ抽出

def _module_trees(tree: Tree) -> dict[str, Tree]:
    return {str(c.children[0]): c for c in tree.children if isinstance(c, Tree) and c.data == "module"}


def _active_items(items, parameters: dict[str, int]):
    """generate if/else は rtl_lite_sim と同じ規則（最初に真となる分岐）で展開する。"""
    for item in items:
        if not isinstance(item, Tree):
            continue
        if item.data != "generate_block":
            yield item
            continue
        for branch in item.children:
            if not isinstance(branch, Tree):
                continue
            if branch.data == "generate_else_branch":
                yield from _active_items(branch.children, parameters)
                break
            cond = rp.HdlTransformer().transform(branch.children[0])
            if rp._const_eval(cond, parameters) != 0:
                yield from _active_items(branch.children[1:], parameters)
                break


def extract_scope(result: dict, sources: SourceSet, module_name: str, scope_name: str) -> dict:
    """1モジュール分の「文（読み書き集合）」と「インスタンス接続」を共通JSON形式で返す。"""
    modules = result["modules"]
    module = modules[module_name]
    params = set(module.parameters)
    mtree = _module_trees(result["tree"])[module_name]
    widths = {port.name: port.width for port in module.ports}
    for net in module.nets:
        for name in net.names:
            widths[name] = net.width
    for memory in module.memories:
        widths[memory.name] = memory.width

    def clean(names: set[str]) -> list[str]:
        return sorted(n for n in names if n not in params)

    lifted_by_wire = {f"{CONN_PREFIX}{i['instance']}__{i['port']}": i for i in result["lifted"] if i["kind"] == "lifted"}
    lifted_exprs: dict[str, object] = {}
    statements: list[dict] = []
    instances: list[dict] = []
    transformer = rp.HdlTransformer()
    for item in _active_items(mtree.children[1:], module.parameters):
        if item.data in ("parameter_header", "port_list"):
            continue
        rel, line = sources.locate(item.meta.line)
        reads: set[str] = set()
        writes: set[str] = set()
        if item.data == "assign_stmt":
            node = transformer.transform(item)
            kind = "assign"
            writes.add(node.target)
            expr_refs(node.expr, reads)
        elif item.data == "net_assign_decl":
            _, _, name, expr = transformer.transform(item)
            if name.startswith(CONN_PREFIX):
                lifted_exprs[name] = expr
                continue
            kind = "decl_assign"
            writes.add(name)
            expr_refs(expr, reads)
        elif item.data == "always_ff_block":
            node = transformer.transform(item)
            kind = "always_ff"
            reads.add(node.clock_signal)
            stmts_rw(node.body, reads, writes)
        elif item.data == "always_comb_block":
            node = transformer.transform(item)
            kind = "always_comb"
            stmts_rw(node.body, reads, writes)
        elif item.data == "instance_stmt":
            instances.append({"node": transformer.transform(item), "file": rel, "line": line})
            continue
        else:
            continue
        statements.append({"id": f"{rel}:{line}", "kind": kind, "file": rel, "line": line,
                           "reads": clean(reads), "writes": clean(writes)})

    evaluated = {inst.instance_name: inst for inst in module.instances}  # #(...) は親パラメータで評価済み
    inst_records: list[dict] = []
    for entry in instances:
        inst: Instance = evaluated[entry["node"].instance_name]
        child = modules[inst.module_name]
        ports = []
        for port in child.ports:
            conn = inst.connections.get(port.name)
            record = {"port": port.name, "dir": port.direction, "width": port.width, "reads": [], "writes": [],
                      "expr": None, "class": "unconnected"}
            if conn is None:
                ports.append(record)
                continue
            if isinstance(conn, int):
                record.update({"expr": str(conn), "class": "const"})
            elif conn in lifted_by_wire:
                expr = lifted_exprs[conn]
                meta = lifted_by_wire[conn]
                refs = clean(expr_refs(expr, set()))
                record["expr"] = meta["expr"]
                if is_wiring(expr):
                    record["class"] = "wiring" if refs else "const"
                    (record["writes"] if port.direction == "output" else record["reads"]).extend(refs)
                elif port.direction == "output":
                    record["class"] = "output_expr"
                    record["writes"].extend(refs)
                else:
                    record["class"] = "logic"
                    synthetic = f"{inst.instance_name}.{port.name}"
                    record["reads"].append(synthetic)
                    widths[synthetic] = port.width
                    file, line = meta["where"].rsplit(":", 1)
                    statements.append({"id": f"conn:{synthetic}", "kind": "conn_logic", "file": file,
                                       "line": int(line), "reads": refs, "writes": [synthetic],
                                       "expr": meta["expr"]})
            else:
                record.update({"expr": conn, "class": "wiring"})
                if port.direction in ("output", "inout"):
                    record["writes"].append(conn)
                if port.direction in ("input", "inout"):
                    record["reads"].append(conn)
            ports.append(record)
        inst_records.append({"name": inst.instance_name, "module": inst.module_name, "file": entry["file"],
                             "line": entry["line"], "params": dict(inst.param_overrides), "ports": ports,
                             "child_body_stubbed": inst.module_name in result["stubbed"]})
    return {
        "scope": scope_name,
        "module": module_name,
        "ports": [{"name": p.name, "dir": p.direction, "width": p.width} for p in module.ports],
        "params": dict(module.parameters),
        "widths": {k: v for k, v in widths.items() if not k.startswith(CONN_PREFIX)},
        "statements": sorted(statements, key=lambda s: (s["file"], s["line"], s["id"])),
        "instances": inst_records,
    }
