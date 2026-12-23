"""rtl_lite_sim フェーズ1: latkの文法(grammar.lark)からASTへ変換するパーサー。"""
from __future__ import annotations

from pathlib import Path

from lark import Lark, Transformer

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
    Ternary,
    UnaryOp,
)
from .literals import parse_number_literal

_GRAMMAR_PATH = Path(__file__).parent / "grammar.lark"


def preprocess_source(source: str, defines: set[str] | None = None) -> str:
    """Verilogの条件付きプリプロセッサを最小限評価し、非アクティブ行を空行にする。"""
    active_defines = set(defines or set())
    stack: list[tuple[bool, bool]] = []
    active = True
    output: list[str] = []

    for line in source.splitlines():
        stripped = line.strip()
        if stripped.startswith("`define"):
            parts = stripped.split()
            if active and len(parts) >= 2:
                active_defines.add(parts[1].split("(", 1)[0])
            output.append("")
        elif stripped.startswith("`ifdef"):
            name = stripped.split()[1]
            cond = name in active_defines
            stack.append((active, cond))
            active = active and cond
            output.append("")
        elif stripped.startswith("`ifndef"):
            name = stripped.split()[1]
            cond = name not in active_defines
            stack.append((active, cond))
            active = active and cond
            output.append("")
        elif stripped.startswith("`else"):
            parent_active, previous_cond = stack[-1]
            active = parent_active and not previous_cond
            stack[-1] = (parent_active, not previous_cond)
            output.append("")
        elif stripped.startswith("`endif"):
            parent_active, _ = stack.pop()
            active = parent_active
            output.append("")
        elif stripped.startswith("`FORMAL_KEEP"):
            output.append(line.replace("`FORMAL_KEEP", "", 1) if active else "")
        elif stripped.startswith("`"):
            output.append("if (1) begin end" if active and "(" in stripped else "")
        else:
            output.append(line if active else "")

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
        value, width = parse_number_literal(str(children[0]))
        return Number(value=value, width=width)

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
        msb, lsb = _resolve_range(range_val, {})
        return [Port(name=name, direction=direction, msb=msb, lsb=lsb)]

    def bare_port(self, children):
        return ("bare", str(children[0]))

    def port_list(self, children):
        ports: list[Port] = []
        last_direction = "input"
        last_range = (0, 0)
        for child in children:
            if isinstance(child, list):
                ports.extend(child)
                if child:
                    last_direction = child[-1].direction
                    last_range = (child[-1].msb, child[-1].lsb)
            elif isinstance(child, tuple) and child[0] == "bare":
                msb, lsb = last_range
                ports.append(Port(name=child[1], direction=last_direction, msb=msb, lsb=lsb))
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

    def assign_stmt(self, children):
        target_tok, expr = children
        return Assign(target=str(target_tok), expr=expr)

    # ---- always_ff/手続き文 ----
    def posedge(self, children):
        return "posedge"

    def negedge(self, children):
        return "negedge"

    def stmt_block(self, children):
        return [child for child in children if child is not None]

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
        selector, *items = children
        return CaseStmt(selector=selector, items=items)

    def always_ff_block(self, children):
        edge, clk_tok, body = children
        return AlwaysFF(clock_signal=str(clk_tok), clock_edge=edge, body=body)

    def always_comb_block(self, children):
        body = children[-1]
        return AlwaysComb(body=body)

    # ---- パラメータ/インスタンス ----
    def header_param(self, children):
        name_tok = children[-2]
        expr = children[-1]
        return ParamDecl(name=str(name_tok), value=expr)

    def header_param_list(self, children):
        return list(children)

    def parameter_header(self, children):
        return list(children[0]) if children else []

    def parameter_decl(self, children):
        name_tok = children[-2]
        expr = children[-1]
        return ParamDecl(name=str(name_tok), value=expr)

    def conn_name(self, children):
        return str(children[0])

    def conn_const(self, children):
        return int(children[0])

    def conn(self, children):
        name_tok, value = children
        return (str(name_tok), value)

    def conn_list(self, children):
        return dict(children)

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
            connections=connections or {},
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
        items = children[idx + 1:]
        ports: list[Port] = port_list_val if port_list_val is not None else []
        nets: list[NetDecl] = []
        memories: list[MemoryDecl] = []
        assigns: list[Assign] = []
        always_blocks: list[AlwaysFF] = []
        always_comb_blocks: list[AlwaysComb] = []
        parameters: dict[str, int] = {}
        for param in header_params:
            parameters[param.name] = _const_eval(param.value, parameters)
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
                _, range_val, name, expr = child
                msb, lsb = _resolve_range(range_val, parameters)
                nets.append(NetDecl(names=[name], msb=msb, lsb=lsb))
                assigns.append(Assign(target=name, expr=expr))
            elif isinstance(child, tuple) and child[0] == "integer_decl":
                nets.append(NetDecl(names=child[1], msb=31, lsb=0))
            elif isinstance(child, Assign):
                assigns.append(child)
            elif isinstance(child, AlwaysFF):
                always_blocks.append(child)
            elif isinstance(child, AlwaysComb):
                always_comb_blocks.append(child)
            elif isinstance(child, ParamDecl):
                parameters[child.name] = _const_eval(child.value, parameters)
            elif isinstance(child, Instance):
                child.param_overrides = {
                    name: _const_eval(expr, parameters) for name, expr in child.param_overrides.items()
                }
                instances.append(child)

        for child in items:
            if isinstance(child, tuple) and child[0] == "generate":
                for cond, branch_items in child[1]:
                    if cond is None or _const_eval(cond, parameters) != 0:
                        for branch_item in branch_items:
                            handle_item(branch_item)
                        break
            else:
                handle_item(child)
        return Module(
            name=str(name_tok),
            ports=ports,
            nets=nets,
            memories=memories,
            assigns=assigns,
            always_blocks=always_blocks,
            always_comb_blocks=always_comb_blocks,
            parameters=parameters,
            instances=instances,
        )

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
