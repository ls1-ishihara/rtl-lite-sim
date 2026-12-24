"""ブロック図用の構造抽出: 1モジュール分の「文（読み書き集合）」と「インスタンス接続」をJSON形式で返す。

rtl_lite_sim の前処理・文法(grammar.lark)・HdlTransformer をそのまま使い、位置情報付きで解析する。
インスタンスの #(...) は Module.specialize で子モジュールへ反映する。出力は blockdiag.build_graph の入力になる。
PicoRV32 試行（external_cases/picorv32/block_diagram_trial_20261209）の経路Aを本体へ取り込んだもの。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from lark import Lark, Tree
from lark.exceptions import LarkError, UnexpectedInput, VisitError

from . import parser as rp
from .source_io import read_rtl_text
from .ast_nodes import (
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
    Clog2,
)

@lru_cache(maxsize=1)
def _position_parser() -> Lark:
    """位置情報付きの LALR パーサ（シミュレーション用の parser._parser とは別。初回使用時に生成する）。"""
    return Lark(rp._GRAMMAR_PATH.read_text(encoding="utf-8"), parser="lalr", propagate_positions=True)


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


# ---------------------------------------------------------------- 解析

def parse_sources(sources: SourceSet) -> dict:
    """連結ソースを rtl_lite_sim の前処理・文法・Transformer でそのまま解析する（前処理シムなし）。"""
    text = rp.preprocess_source("\n".join(sources.lines) + "\n")
    try:
        tree = _position_parser().parse(text)
    except UnexpectedInput as exc:
        line = getattr(exc, "line", None)
        return {"ok": False, "error": f"{type(exc).__name__}: {str(exc).splitlines()[0]}",
                "where": "%s:%s" % sources.locate(line) if line else "?"}
    try:
        modules = rp.HdlTransformer().transform(tree)
    except VisitError as exc:
        meta = getattr(exc.obj, "meta", None)
        line = getattr(meta, "line", None) if meta is not None and not getattr(meta, "empty", True) else None
        return {"ok": False, "error": f"{type(exc.orig_exc).__name__}: {exc.orig_exc}",
                "where": "%s:%s" % sources.locate(line) if line else "?"}
    except LarkError as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}", "where": "?"}
    return {"ok": True, "tree": tree, "modules": modules, "text": text}


# ---------------------------------------------------------------- 読み書き集合

def expr_refs(expr, out: set[str]) -> set[str]:
    if isinstance(expr, SignalRef):
        out.add(expr.name)
    elif isinstance(expr, BinOp):
        expr_refs(expr.left, out)
        expr_refs(expr.right, out)
    elif isinstance(expr, (UnaryOp, ReductionOp, SignedCast, UnsignedCast, Clog2)):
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


def _conn_sites(item: Tree, text: str, port_names: list[str]) -> dict[str, dict]:
    """instance_stmt の各接続について、式の開始行と式のソース文字列を返す。

    位置指定接続は子モジュールのポート順 port_names に対応付ける（空の接続も site として返す）。
    """
    sites: dict[str, dict] = {}
    conn_list = next(c for c in item.children if isinstance(c, Tree) and c.data == "conn_list")
    for index, sub in enumerate(c for c in conn_list.children if isinstance(c, Tree)):
        if sub.data == "conn":
            port, expr = str(sub.children[0]), sub.children[1]
        elif index < len(port_names):
            port, expr = port_names[index], sub.children[0]
        else:
            continue
        if isinstance(expr, Tree) and not expr.meta.empty:
            source = re.sub(r"//[^\n]*|/\*.*?\*/", " ", text[expr.meta.start_pos:expr.meta.end_pos], flags=re.S)
            sites[port] = {"line": expr.meta.line, "expr": " ".join(source.split())}
        else:
            sites[port] = {"line": sub.meta.line if not sub.meta.empty else item.meta.line, "expr": None}
    return sites


def extract_scope(result: dict, sources: SourceSet, module_name: str, scope_name: str,
                  overrides: dict[str, int] | None = None) -> dict:
    """1モジュール分の「文（読み書き集合）」と「インスタンス接続」を共通JSON形式で返す。

    overrides は親インスタンスの #(...) 値。Module.specialize で generate 枝・幅・子インスタンスへ反映する。
    """
    modules = result["modules"]
    module = modules[module_name].specialize(overrides or {})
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
            if node.lhs is None:
                writes.add(node.target)
            else:
                _lhs_rw(node.lhs, reads, writes)
            expr_refs(node.expr, reads)
        elif item.data == "net_assign_decl":
            _, _, name, expr = transformer.transform(item)
            kind = "decl_assign"
            writes.add(name)
            expr_refs(expr, reads)
        elif item.data == "always_ff_block":
            node = transformer.transform(item)
            kind = "always_ff"
            reads.add(node.clock_signal)
            reads.update(signal for _, signal in node.async_resets)
            stmts_rw(node.body, reads, writes)
        elif item.data == "always_comb_block":
            node = transformer.transform(item)
            kind = "always_comb"
            stmts_rw(node.body, reads, writes)
        elif item.data == "instance_stmt":
            name = next(str(c) for c in item.children[1:] if not isinstance(c, Tree) and c is not None)
            instances.append({"name": name, "file": rel, "line": line, "tree": item})
            continue
        else:
            continue
        statements.append({"id": f"{rel}:{line}", "kind": kind, "file": rel, "line": line,
                           "reads": clean(reads), "writes": clean(writes)})

    evaluated = {inst.instance_name: inst for inst in module.instances}  # #(...) は親パラメータで評価済み
    inst_records: list[dict] = []
    for entry in instances:
        inst: Instance = evaluated[entry["name"]]
        child = modules[inst.module_name].specialize(inst.param_overrides, inst.param_override_widths)
        connections = inst.resolve_connections(child)
        sites = _conn_sites(entry["tree"], result["text"], [port.name for port in child.ports])
        ports = []
        for port in child.ports:
            conn = connections.get(port.name)
            record = {"port": port.name, "dir": port.direction, "width": port.width, "reads": [], "writes": [],
                      "expr": None, "class": "unconnected"}
            if conn is None:
                ports.append(record)
                continue
            if isinstance(conn, int):
                record.update({"expr": str(conn), "class": "const"})
            elif isinstance(conn, str):
                record.update({"expr": conn, "class": "wiring"})
                if port.direction in ("output", "inout"):
                    record["writes"].append(conn)
                if port.direction in ("input", "inout"):
                    record["reads"].append(conn)
            else:
                site = sites[port.name]
                refs = clean(expr_refs(conn, set()))
                record["expr"] = site["expr"]
                if is_wiring(conn):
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
                    file, line = sources.locate(site["line"])
                    statements.append({"id": f"conn:{synthetic}", "kind": "conn_logic", "file": file,
                                       "line": line, "reads": refs, "writes": [synthetic],
                                       "expr": site["expr"]})
            ports.append(record)
        inst_records.append({"name": inst.instance_name, "module": inst.module_name, "file": entry["file"],
                             "line": entry["line"], "params": dict(inst.param_overrides), "ports": ports})
    return {
        "scope": scope_name,
        "module": module_name,
        "ports": [{"name": p.name, "dir": p.direction, "width": p.width} for p in module.ports],
        "params": dict(module.parameters),
        "widths": widths,
        "statements": sorted(statements, key=lambda s: (s["file"], s["line"], s["id"])),
        "instances": inst_records,
    }


# ---------------------------------------------------------------- ファイルからの読み込み

def find_top(modules: dict) -> str:
    """トップモジュールを決める: `top` という名前 → 単一モジュール → どこからもインスタンスされない唯一のモジュール。"""
    if "top" in modules:
        return "top"
    if len(modules) == 1:
        return next(iter(modules))
    instantiated = {inst.module_name for module in modules.values() for inst in module.instances}
    candidates = [name for name in modules if name not in instantiated]
    if len(candidates) == 1:
        return candidates[0]
    raise ValueError(f"トップモジュールを決定できません。top を指定してください（候補: {', '.join(candidates or modules)}）")


def load_scope(paths, top: str | None = None, overrides: dict[str, int] | None = None) -> dict:
    """RTL ファイル群（連結して解析）から top モジュールのスコープJSONを返す。

    文・インスタンスの "file" には、渡したパスを '/' 区切りにした文字列が入る（作図設定 section_file もこの形で指定する）。
    overrides はトップモジュール自身のパラメータ上書き（#(...) 相当）。
    """
    sources = SourceSet([(Path(p).as_posix(), read_rtl_text(p)) for p in paths])
    result = parse_sources(sources)
    if not result["ok"]:
        raise ValueError(f"RTL の解析に失敗しました（{result['where']}）: {result['error']}")
    modules = result["modules"]
    top = top or find_top(modules)
    if top not in modules:
        raise ValueError(f"モジュール {top} が見つかりません（定義済み: {', '.join(modules)}）")
    unknown = sorted(set(overrides or {}) - set(modules[top].parameters))
    if unknown:
        raise ValueError(f"モジュール {top} にパラメータ {', '.join(unknown)} はありません")
    return extract_scope(result, sources, top, top, overrides)
