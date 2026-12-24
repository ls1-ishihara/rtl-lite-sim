"""rtl_lite_sim フェーズ1: latkの文法(grammar.lark)からASTへ変換するパーサー。"""
from __future__ import annotations

import re
from pathlib import Path

from lark import Lark, Token, Transformer

from .ast_nodes import (
    Assign,
    AlwaysComb,
    AlwaysFF,
    BlockingAssign,
    BinOp,
    BitSelect,
    CaseItem,
    CaseStmt,
    Concat,
    ConcatLValue,
    ForStmt,
    IfStmt,
    IndexedPartSelect,
    Instance,
    LValue,
    MemoryDecl,
    Module,
    NetDecl,
    NonblockingAssign,
    Number,
    ParamDecl,
    PartSelect,
    Port,
    RangeExpr,
    ReductionOp,
    Replication,
    SignalRef,
    SignedCast,
    UnsignedCast,
    Clog2,
    Ternary,
    UnaryOp,
)
from .evaluator import clog2, collect_signal_refs, expr_width
from .literals import parse_number_literal_masks

_GRAMMAR_PATH = Path(__file__).parent / "grammar.lark"

_DIRECTIVE = re.compile(r"`(define|undef|ifdef|ifndef|elsif|else|endif)\b\s*([A-Za-z_][A-Za-z0-9_$]*)?")
_MACRO_USE = re.compile(r"`([A-Za-z_][A-Za-z0-9_$]*)")
_DEFINE = re.compile(r"`define\s+([A-Za-z_][A-Za-z0-9_$]*)(\()?(.*)$", re.S)
_STRAY_BACKSLASH = re.compile(r"(?<!\\)\\[ \t]*$")
_MAX_MACRO_DEPTH = 16


def _record_define(macros: dict[str, str | None], text: str) -> None:
    match = _DEFINE.match(text)
    if not match:
        return
    name, paren, body = match.groups()
    if paren:
        macros[name] = None  # function-likeマクロは展開しない（呼び出し行は空の文に置き換える）
        return
    body = re.sub(r"/\*.*?\*/", " ", body, flags=re.S)
    macros[name] = body.split("//", 1)[0].strip()


def _expand_macros(line: str, macros: dict[str, str | None]) -> str:
    for _ in range(_MAX_MACRO_DEPTH):
        changed = False

        def substitute(match: re.Match) -> str:
            nonlocal changed
            name = match.group(1)
            if name in macros and macros[name] is not None:
                changed = True
                return macros[name]
            if name == "FORMAL_KEEP" and name not in macros:
                # PicoRV32の属性用マクロ。未定義でも宣言行を残す（従来互換）
                changed = True
                return ""
            return match.group(0)

        line = _MACRO_USE.sub(substitute, line)
        if not changed:
            break
    return line


def preprocess_source(source: str, defines: set[str] | dict[str, str] | None = None) -> str:
    """Verilogプリプロセッサを最小限評価する。行数（各行の行番号）は保存する。

    - `ifdef / `ifndef / `elsif / `else / `endif: 非アクティブ行を空行にする
    - `define / `undef: マクロ表を更新する（行末 `\\` の継続行も空行にする）
    - object-likeマクロ（`NAME）はアクティブ行の中で本体へ展開する
    - function-likeマクロ・未定義マクロで始まる行は、"(" を含めば空の文、含まなければ空行にする
    - `define の外で行末に残った単独の `\\`（例: `assign a = b;\\`）は取り除く（エスケープ識別子にはならないため）
    """
    macros: dict[str, str | None] = {}
    if isinstance(defines, dict):
        macros.update(defines)
    else:
        macros.update({name: "" for name in defines or ()})
    stack: list[tuple[bool, bool]] = []  # (親がアクティブか, いずれかの分岐を採用済みか)
    active = True
    output: list[str] = []
    lines = source.splitlines()
    index = 0
    while index < len(lines):
        line = lines[index]
        stripped = line.strip()
        directive = _DIRECTIVE.match(stripped)
        if directive is None:
            if not active:
                output.append("")
            else:
                expanded = _STRAY_BACKSLASH.sub("", _expand_macros(line, macros))
                if expanded.lstrip().startswith("`"):
                    output.append("if (1) begin end" if "(" in expanded else "")
                else:
                    output.append(expanded)
            index += 1
            continue
        kind, name = directive.groups()
        if kind == "define":
            text = stripped
            consumed = 1
            while text.endswith("\\") and index + consumed < len(lines):
                text = text[:-1] + "\n" + lines[index + consumed].strip()
                consumed += 1
            if active:
                _record_define(macros, text)
            output.extend([""] * consumed)
            index += consumed
            continue
        if kind == "undef":
            if active and name:
                macros.pop(name, None)
        elif kind in ("ifdef", "ifndef"):
            cond = (name in macros) == (kind == "ifdef")
            stack.append((active, cond))
            active = active and cond
        elif kind == "elsif":
            if not stack:
                raise ValueError("`elsif に対応する `ifdef/`ifndef がありません")
            parent_active, taken = stack[-1]
            cond = not taken and name in macros
            stack[-1] = (parent_active, taken or cond)
            active = parent_active and cond
        elif kind == "else":
            if not stack:
                raise ValueError("`else に対応する `ifdef/`ifndef がありません")
            parent_active, taken = stack[-1]
            stack[-1] = (parent_active, True)
            active = parent_active and not taken
        else:
            if not stack:
                raise ValueError("`endif に対応する `ifdef/`ifndef がありません")
            active = stack.pop()[0]
        output.append("")
        index += 1

    return "\n".join(output) + ("\n" if source.endswith("\n") else "")


def _fold_binop(self, children):
    node = children[0]
    i = 1
    while i < len(children):
        op = str(children[i])
        right = children[i + 1]
        node = BinOp(op=op, left=node, right=right)
        i += 2
    return node


def _const_eval(expr, constants: dict[str, int]) -> int:
    if isinstance(expr, Number):
        return expr.value
    if isinstance(expr, SignalRef):
        return constants[expr.name]
    if isinstance(expr, BinOp):
        left = _const_eval(expr.left, constants)
        right = _const_eval(expr.right, constants)
        if expr.op == "+":
            return left + right
        if expr.op == "-":
            return left - right
        if expr.op == "*":
            return left * right
        if expr.op == "/":
            return 0 if right == 0 else left // right
        if expr.op == "%":
            return 0 if right == 0 else left % right
        if expr.op == "&&":
            return 1 if left != 0 and right != 0 else 0
        if expr.op == "||":
            return 1 if left != 0 or right != 0 else 0
        if expr.op == "&":
            return left & right
        if expr.op == "|":
            return left | right
        if expr.op == "^":
            return left ^ right
        if expr.op == "<<":
            return left << right
        if expr.op == ">>":
            return left >> right
        if expr.op == ">>>":
            return left >> right
        if expr.op == "==":
            return 1 if left == right else 0
        if expr.op == "!=":
            return 1 if left != right else 0
        if expr.op == "<":
            return 1 if left < right else 0
        if expr.op == "<=":
            return 1 if left <= right else 0
        if expr.op == ">":
            return 1 if left > right else 0
        if expr.op == ">=":
            return 1 if left >= right else 0
    if isinstance(expr, UnaryOp):
        value = _const_eval(expr.operand, constants)
        if expr.op == "-":
            return -value
        if expr.op == "!":
            return 0 if value != 0 else 1
        if expr.op == "~":
            return ~value
    if isinstance(expr, ReductionOp):
        value = _const_eval(expr.operand, constants)
        if expr.op == "|":
            return 1 if value != 0 else 0
        if expr.op == "&":
            return 1 if value != 0 else 0
        if expr.op == "^":
            return value.bit_count() & 1
    if isinstance(expr, SignedCast):
        return _const_eval(expr.operand, constants)
    if isinstance(expr, UnsignedCast):
        return _const_eval(expr.operand, constants)
    if isinstance(expr, Clog2):
        return clog2(_const_eval(expr.operand, constants))
    if isinstance(expr, Ternary):
        return _const_eval(expr.then_expr if _const_eval(expr.cond, constants) != 0 else expr.else_expr, constants)
    if isinstance(expr, Concat):
        value = 0
        for part in expr.parts:
            if not isinstance(part, Number) or part.width is None:
                raise ValueError(f"concat内の定数式はサイズ付き数値のみサポートします: {expr!r}")
            value = (value << part.width) | part.value
        return value
    raise ValueError(f"定数式として評価できません: {expr!r}")


def _resolve_range(range_val: RangeExpr | None, constants: dict[str, int]) -> tuple[int, int]:
    if range_val is None:
        return (0, 0)
    return (_const_eval(range_val.msb, constants), _const_eval(range_val.lsb, constants))


def lhs_base_name(lhs) -> str:
    """左辺の代表信号名（連結なら先頭要素の信号名）。"""
    while isinstance(lhs, ConcatLValue):
        lhs = lhs.parts[0]
    return lhs.name


def fold_lhs_indexes(lhs, constants: dict[str, int]):
    """左辺の添字を定数へ畳み込む。部分選択(+:/-:を含む)は ("part", Number, Number) に正規化する。"""
    if isinstance(lhs, ConcatLValue):
        return ConcatLValue(parts=[fold_lhs_indexes(part, constants) for part in lhs.parts])
    indexes = []
    try:
        for index in lhs.indexes:
            if isinstance(index, tuple) and index[0] == "part":
                msb = _const_eval(index[1], constants)
                lsb = _const_eval(index[2], constants)
            elif isinstance(index, tuple) and index[0] == "indexed_part":
                base = _const_eval(index[1], constants)
                width = _const_eval(index[2], constants)
                msb, lsb = (base + width - 1, base) if index[3] == "+:" else (base, base - width + 1)
            else:
                indexes.append(Number(value=_const_eval(index, constants), width=None))
                continue
            indexes.append(("part", Number(value=msb, width=None), Number(value=lsb, width=None)))
    except (KeyError, ValueError) as exc:
        raise ValueError(f"assign/出力接続の左辺 '{lhs.name}' の添字は定数式である必要があります") from exc
    return LValue(name=lhs.name, indexes=indexes)


def _param_expr_width(expr, param_widths: dict[str, int]) -> int | None:
    """パラメータ値（または #(...) 上書き）の式の自己決定幅。サイズなし定数・幅を決められない式は None。"""
    if isinstance(expr, Number) and expr.width is None:
        return None
    try:
        return expr_width(expr, param_widths)
    except (KeyError, ValueError):
        return None


def _build_module(
    name: str,
    header_params: list[ParamDecl],
    port_templates: list[Port],
    items: list,
    overrides: dict[str, int],
    builder,
    override_widths: dict[str, int | None] | None = None,
) -> Module:
    """モジュール定義の各要素からModuleを組み立てる。overridesはインスタンスの#(...)上書き値。

    パラメータの幅は、宣言範囲 > integer(32) > 上書き式の幅（override_widths。サイズなし定数は32） >
    既定値の式の自己決定幅（サイズなし定数は32）の順で決める。override_widths を渡さない上書き
    （CLI の --param など）は既定値の式の幅を保ち、値が収まらない場合だけ広げる。
    """
    nets: list[NetDecl] = []
    memories: list[MemoryDecl] = []
    assigns: list[Assign] = []
    always_blocks: list[AlwaysFF] = []
    always_comb_blocks: list[AlwaysComb] = []
    parameters: dict[str, int] = {}
    param_widths: dict[str, int] = {}

    def declare_param(decl: ParamDecl) -> None:
        overridden = decl.name in overrides
        value = overrides[decl.name] if overridden else _const_eval(decl.value, parameters)
        parameters[decl.name] = value
        if decl.range_expr is not None:
            msb, lsb = _resolve_range(decl.range_expr, parameters)
            width = abs(msb - lsb) + 1
        elif decl.is_integer:
            width = 32
        elif overridden and override_widths is not None:
            given = override_widths.get(decl.name)
            width = given if given is not None else max(32, value.bit_length())
        else:
            width = _param_expr_width(decl.value, param_widths) or 32
            if overridden:
                width = max(width, value.bit_length())
        param_widths[decl.name] = width

    for param in header_params:
        declare_param(param)
    instances: list[Instance] = []

    def handle_item(child):
        if child is None:
            return
        if isinstance(child, tuple) and child[0] == "net_decl":
            data_range = child[1]
            decls = child[2]
            msb, lsb = _resolve_range(data_range, parameters)
            scalar_names: list[str] = []
            for decl in decls:
                if decl[0] == "scalar":
                    scalar_names.append(decl[1])
                else:
                    first_index, last_index = _resolve_range(decl[2], parameters)
                    memories.append(
                        MemoryDecl(
                            name=decl[1],
                            msb=msb,
                            lsb=lsb,
                            first_index=first_index,
                            last_index=last_index,
                        )
                    )
            if scalar_names:
                nets.append(NetDecl(names=scalar_names, msb=msb, lsb=lsb))
        elif isinstance(child, tuple) and child[0] == "decl_assign":
            _, range_val, decl_name, expr = child
            msb, lsb = _resolve_range(range_val, parameters)
            nets.append(NetDecl(names=[decl_name], msb=msb, lsb=lsb))
            assigns.append(Assign(target=decl_name, expr=expr))
        elif isinstance(child, tuple) and child[0] == "integer_decl":
            nets.append(NetDecl(names=child[1], msb=31, lsb=0))
        elif isinstance(child, Assign):
            if child.lhs is None:
                assigns.append(child)
            else:
                assigns.append(Assign(target=child.target, expr=child.expr, lhs=fold_lhs_indexes(child.lhs, parameters)))
        elif isinstance(child, AlwaysFF):
            always_blocks.append(child)
        elif isinstance(child, AlwaysComb):
            always_comb_blocks.append(child)
        elif isinstance(child, ParamDecl):
            declare_param(child)
        elif isinstance(child, tuple) and child[0] == "param_decls":
            for decl in child[1]:
                declare_param(decl)
        elif isinstance(child, Instance):
            instances.append(
                Instance(
                    module_name=child.module_name,
                    instance_name=child.instance_name,
                    param_overrides={
                        pname: _const_eval(expr, parameters) for pname, expr in child.param_overrides.items()
                    },
                    connections=dict(child.connections),
                    param_override_widths={
                        pname: _param_expr_width(expr, param_widths) for pname, expr in child.param_overrides.items()
                    },
                    positional=None if child.positional is None else list(child.positional),
                )
            )

    for child in items:
        if isinstance(child, tuple) and child[0] == "generate":
            for cond, branch_items in child[1]:
                if cond is None or _const_eval(cond, parameters) != 0:
                    for branch_item in branch_items:
                        handle_item(branch_item)
                    break
        else:
            handle_item(child)
    ports = [
        port
        if port.range_expr is None
        else Port(
            name=port.name,
            direction=port.direction,
            msb=_resolve_range(port.range_expr, parameters)[0],
            lsb=_resolve_range(port.range_expr, parameters)[1],
            range_expr=port.range_expr,
        )
        for port in port_templates
    ]
    return Module(
        name=name,
        ports=ports,
        nets=nets,
        memories=memories,
        assigns=assigns,
        always_blocks=always_blocks,
        always_comb_blocks=always_comb_blocks,
        parameters=parameters,
        instances=instances,
        param_widths=param_widths,
        _builder=builder,
    )


def _merge_port_decls(module_name: str, port_templates: list[Port], items: list) -> tuple[list[Port], list]:
    """非ANSI形式（module m(a, b); input a; output [7:0] b;）の本体側ポート宣言をポートリストへ反映する。"""
    decls: dict[str, tuple[str, RangeExpr | None]] = {}
    rest = []
    for item in items:
        if isinstance(item, tuple) and item[0] == "port_decl":
            _, direction, range_val, names = item
            for port_name in names:
                decls[port_name] = (direction, range_val)
        else:
            rest.append(item)
    if not decls:
        return port_templates, items
    unknown = sorted(set(decls) - {port.name for port in port_templates})
    if unknown:
        raise ValueError(f"モジュール {module_name} のポート宣言 {', '.join(unknown)} がポートリストにありません")
    merged: list[Port] = []
    for port in port_templates:
        if port.name not in decls:
            merged.append(port)
            continue
        direction, range_val = decls[port.name]
        try:
            msb, lsb = _resolve_range(range_val, {})
        except (KeyError, ValueError):
            msb, lsb = 0, 0  # パラメータ依存の幅はモジュール構築時に解決する
        merged.append(Port(name=port.name, direction=direction, msb=msb, lsb=lsb, range_expr=range_val))
    return merged, rest


class HdlTransformer(Transformer):
    # ---- 式 ----
    logic_or = _fold_binop
    logic_and = _fold_binop
    bit_or = _fold_binop
    bit_xor = _fold_binop
    bit_and = _fold_binop
    equality = _fold_binop
    relational = _fold_binop
    shift = _fold_binop
    additive = _fold_binop
    multiplicative = _fold_binop

    def ternary(self, children):
        cond, then_expr, else_expr = children
        return Ternary(cond=cond, then_expr=then_expr, else_expr=else_expr)

    def bit_not(self, children):
        return UnaryOp(op="~", operand=children[1])

    def logic_not(self, children):
        return UnaryOp(op="!", operand=children[1])

    def negate(self, children):
        return UnaryOp(op="-", operand=children[1])

    def reduce_or(self, children):
        return ReductionOp(op="|", operand=children[1])

    def reduce_and(self, children):
        return ReductionOp(op="&", operand=children[1])

    def reduce_xor(self, children):
        return ReductionOp(op="^", operand=children[1])

    def number(self, children):
        value, width, xmask, zmask = parse_number_literal_masks(str(children[0]))
        return Number(value=value, width=width, xmask=xmask, zmask=zmask)

    def string_literal(self, children):
        text = str(children[0])[1:-1]
        value = 0
        for byte in text.encode("ascii", errors="ignore"):
            value = (value << 8) | byte
        return Number(value=value, width=max(8 * len(text), 1))

    def signal_ref(self, children):
        return SignalRef(name=str(children[0]))

    def signed_cast(self, children):
        return SignedCast(operand=children[1])

    def unsigned_cast(self, children):
        return UnsignedCast(operand=children[1])

    def clog2_call(self, children):
        return Clog2(operand=children[1])

    def concat(self, children):
        return Concat(parts=list(children))

    def replication(self, children):
        return Replication(count=children[0], parts=list(children[1:]))

    def bit_select(self, children):
        base, index = children
        return BitSelect(base=base, index=index)

    def part_select(self, children):
        base, msb_expr, lsb_expr = children
        if not isinstance(msb_expr, Number) or not isinstance(lsb_expr, Number):
            raise ValueError("part-select([msb:lsb])は定数リテラルのみサポートします")
        return PartSelect(base=base, msb=msb_expr.value, lsb=lsb_expr.value)

    def indexed_part_select_plus(self, children):
        base, index, _, width = children
        return IndexedPartSelect(base=base, index=index, width=width, direction="+:")

    def indexed_part_select_minus(self, children):
        base, index, _, width = children
        return IndexedPartSelect(base=base, index=index, width=width, direction="-:")

    # ---- 宣言 ----
    def input_dir(self, children):
        return "input"

    def output_dir(self, children):
        return "output"

    def inout_dir(self, children):
        return "inout"

    def net_kind(self, children):
        return None

    def range(self, children):
        msb_expr, lsb_expr = children
        return RangeExpr(msb=msb_expr, lsb=lsb_expr)

    def port(self, children):
        direction = children[0]
        range_val = None
        name = None
        for child in children[1:]:
            if isinstance(child, RangeExpr):
                range_val = child
            elif child is not None:
                name = str(child)
        try:
            msb, lsb = _resolve_range(range_val, {})
        except (KeyError, ValueError):
            msb, lsb = 0, 0  # パラメータ依存の幅はモジュール構築時に解決する
        return [Port(name=name, direction=direction, msb=msb, lsb=lsb, range_expr=range_val)]

    def bare_port(self, children):
        return ("bare", str(children[0]))

    def port_list(self, children):
        ports: list[Port] = []
        last_direction = "input"
        last_range = (0, 0)
        last_range_expr = None
        for child in children:
            if isinstance(child, list):
                ports.extend(child)
                if child:
                    last_direction = child[-1].direction
                    last_range = (child[-1].msb, child[-1].lsb)
                    last_range_expr = child[-1].range_expr
            elif isinstance(child, tuple) and child[0] == "bare":
                msb, lsb = last_range
                ports.append(
                    Port(name=child[1], direction=last_direction, msb=msb, lsb=lsb, range_expr=last_range_expr)
                )
        return ports

    def name_list(self, children):
        return [str(tok) for tok in children]

    def scalar_decl_name(self, children):
        return ("scalar", str(children[0]))

    def memory_decl_name(self, children):
        name_tok, range_val = children
        return ("memory", str(name_tok), range_val)

    def decl_name_list(self, children):
        return list(children)

    def net_decl(self, children):
        range_val = None
        decls = []
        for child in children:
            if isinstance(child, RangeExpr):
                range_val = child
            elif isinstance(child, list):
                decls = child
        return ("net_decl", range_val, decls)

    def net_assign_decl(self, children):
        range_val = None
        name = None
        expr = children[-1]
        for child in children[:-1]:
            if isinstance(child, RangeExpr):
                range_val = child
            elif child is not None:
                name = str(child)
        return ("decl_assign", range_val, name, expr)

    def port_decl(self, children):
        direction = children[0]
        range_val = next((child for child in children[1:] if isinstance(child, RangeExpr)), None)
        return ("port_decl", direction, range_val, children[-1])

    def assign_stmt(self, children):
        lhs, expr = children
        if isinstance(lhs, LValue) and not lhs.indexes:
            return Assign(target=lhs.name, expr=expr)
        return Assign(target=lhs_base_name(lhs), expr=expr, lhs=lhs)

    # ---- always_ff/手続き文 ----
    def posedge(self, children):
        return "posedge"

    def negedge(self, children):
        return "negedge"

    def stmt_block(self, children):
        return [child for child in children if child is not None]

    def empty_stmt(self, children):
        return None

    def simple_lvalue(self, children):
        return LValue(name=str(children[0]), indexes=list(children[1:]))

    def concat_lvalue(self, children):
        return ConcatLValue(parts=list(children))

    def lvalue_bit_index(self, children):
        return children[0]

    def lvalue_part_index(self, children):
        msb_expr, lsb_expr = children
        return ("part", msb_expr, lsb_expr)

    def lvalue_indexed_part_plus(self, children):
        index, _, width = children
        return ("indexed_part", index, width, "+:")

    def lvalue_indexed_part_minus(self, children):
        index, _, width = children
        return ("indexed_part", index, width, "-:")

    def nonblocking_assign(self, children):
        target = children[0]
        expr = children[-1]
        return NonblockingAssign(target=target, expr=expr)

    def blocking_assign(self, children):
        target = children[0]
        expr = children[-1]
        return BlockingAssign(target=target, expr=expr)

    def blocking_assign_no_semicolon(self, children):
        target = children[0]
        expr = children[-1]
        return BlockingAssign(target=target, expr=expr)

    def for_stmt(self, children):
        parts = [child for child in children if not (hasattr(child, "type") and child.type == "FOR")]
        init, cond, update, body = parts
        return ForStmt(init=init, cond=cond, update=update, body=body)

    def integer_decl(self, children):
        return ("integer_decl", children[-1])

    def initial_block(self, children):
        return None

    def task_block(self, children):
        return None

    def generate_if_branch(self, children):
        cond = children[0]
        return (cond, list(children[1:]))

    def generate_elseif_branch(self, children):
        cond = children[0]
        return (cond, list(children[1:]))

    def generate_else_branch(self, children):
        return (None, list(children))

    def generate_block(self, children):
        branches = [child for child in children if isinstance(child, tuple) and len(child) == 2]
        return ("generate", branches)

    def if_stmt(self, children):
        cond, then_stmts, else_stmts = children
        return IfStmt(cond=cond, then_stmts=then_stmts, else_stmts=else_stmts or [])

    def case_labels(self, children):
        return list(children) if children else None

    def case_item(self, children):
        labels, stmts = children
        return CaseItem(values=labels, stmts=stmts)

    def case_stmt(self, children):
        kind_tok, selector, *items = children
        return CaseStmt(selector=selector, items=items, kind=str(kind_tok))

    def event_expr(self, children):
        edge, name_tok = children
        return (edge, str(name_tok))

    def event_list(self, children):
        return list(children)

    def always_ff_block(self, children):
        events, body = children[0], children[-1]
        if len(events) == 1:
            edge, clock = events[0]
            return AlwaysFF(clock_signal=clock, clock_edge=edge, body=body)
        # 複数エッジ: 本体先頭の if 条件で参照する信号を非同期リセット、残る1つをクロックとみなす
        cond_refs = collect_signal_refs(body[0].cond) if body and isinstance(body[0], IfStmt) else set()
        resets = [event for event in events if event[1] in cond_refs]
        clocks = [event for event in events if event[1] not in cond_refs]
        if len(clocks) != 1 or not resets:
            listed = " or ".join(f"{edge} {name}" for edge, name in events)
            raise ValueError(
                f"always @({listed}) のクロックと非同期リセットを判定できません"
                "（本体先頭の if 条件で参照する信号をリセット、残る1つをクロックとみなします）"
            )
        edge, clock = clocks[0]
        return AlwaysFF(clock_signal=clock, clock_edge=edge, body=body, async_resets=resets)

    def always_comb_block(self, children):
        body = children[-1]
        return AlwaysComb(body=body)

    # ---- パラメータ/インスタンス ----
    @staticmethod
    def _param_type(children):
        range_val = next((child for child in children if isinstance(child, RangeExpr)), None)
        is_integer = any(isinstance(child, Token) and child.type == "INTEGER" for child in children)
        return range_val, is_integer

    def header_param(self, children):
        name_tok = children[-2]
        expr = children[-1]
        range_val, is_integer = self._param_type(children[:-2])
        return ParamDecl(name=str(name_tok), value=expr, range_expr=range_val, is_integer=is_integer)

    def bare_header_param(self, children):
        name_tok, expr = children
        return ("bare_header_param", str(name_tok), expr)

    def header_param_list(self, children):
        params: list[ParamDecl] = []
        range_val, is_integer = None, False
        for child in children:
            if isinstance(child, ParamDecl):
                range_val, is_integer = child.range_expr, child.is_integer
                params.append(child)
            else:
                _, name, expr = child
                params.append(ParamDecl(name=name, value=expr, range_expr=range_val, is_integer=is_integer))
        return params

    def parameter_header(self, children):
        return list(children[0]) if children else []

    def param_assign(self, children):
        name_tok, expr = children
        return (str(name_tok), expr)

    def parameter_decl(self, children):
        range_val, is_integer = self._param_type(children)
        decls = [
            ParamDecl(name=name, value=expr, range_expr=range_val, is_integer=is_integer)
            for name, expr in (child for child in children if isinstance(child, tuple))
        ]
        return decls[0] if len(decls) == 1 else ("param_decls", decls)

    @staticmethod
    def _conn_value(value):
        if isinstance(value, SignalRef):
            return value.name
        if isinstance(value, Number) and value.width is None:
            return value.value
        return value

    def conn(self, children):
        name_tok, value = children
        return (str(name_tok), self._conn_value(value))

    def positional_conn(self, children):
        return (None, self._conn_value(children[0]))  # 名前の代わりに None（位置指定の目印）

    def conn_list(self, children):
        positional = [child for child in children if child[0] is None]
        if not positional:
            return {name: value for name, value in children if value is not None}
        if len(positional) != len(children):
            raise ValueError("インスタンスの名前付き接続 .port(式) と位置指定接続は混在できません")
        values = [value for _, value in positional]
        return {} if values == [None] else values  # `m u();` は接続なし

    def param_override(self, children):
        name_tok, expr = children
        return (str(name_tok), expr)

    def param_override_list(self, children):
        return dict(children)

    def instance_stmt(self, children):
        module_name_tok, param_overrides, instance_name_tok, connections = children
        return Instance(
            module_name=str(module_name_tok),
            instance_name=str(instance_name_tok),
            param_overrides=param_overrides or {},
            connections=connections if isinstance(connections, dict) else {},
            positional=connections if isinstance(connections, list) else None,
        )

    def module(self, children):
        name_tok = children[0]
        idx = 1
        header_params: list[ParamDecl] = []
        if idx < len(children) and (
            children[idx] is None
            or (
                isinstance(children[idx], list)
                and (not children[idx] or isinstance(children[idx][0], ParamDecl))
            )
        ):
            header_params = children[idx] or []
            idx += 1
        port_list_val = children[idx]
        items = list(children[idx + 1:])
        port_templates: list[Port] = port_list_val if port_list_val is not None else []
        name = str(name_tok)
        port_templates, items = _merge_port_decls(name, port_templates, items)

        def builder(overrides: dict[str, int], override_widths: dict[str, int | None] | None = None) -> Module:
            return _build_module(name, header_params, port_templates, items, overrides, builder, override_widths)

        return builder({})

    def start(self, children):
        return {module.name: module for module in children}


_parser = Lark(_GRAMMAR_PATH.read_text(encoding="utf-8"), parser="lalr")


def parse_source(source: str) -> dict[str, Module]:
    """ソース内の全モジュール定義をパースし、モジュール名->Moduleの辞書を返す。"""
    tree = _parser.parse(preprocess_source(source))
    return HdlTransformer().transform(tree)


def parse_module(source: str) -> Module:
    """単一モジュールのソース用の互換用ヘルパー。複数モジュールがあれば最初の1つを返す。"""
    modules = parse_source(source)
    return next(iter(modules.values()))
