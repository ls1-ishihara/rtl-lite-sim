"""rtl_lite_sim フェーズ1: latkの文法(grammar.lark)からASTへ変換するパーサー。"""
from __future__ import annotations

from pathlib import Path

from lark import Lark, Transformer

from .ast_nodes import (
    Assign,
    AlwaysFF,
    BinOp,
    BitSelect,
    CaseItem,
    CaseStmt,
    Concat,
    IfStmt,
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
    Replication,
    SignalRef,
    Ternary,
    UnaryOp,
)
from .literals import parse_number_literal

_GRAMMAR_PATH = Path(__file__).parent / "grammar.lark"


def _fold_binop(self, children):
    node = children[0]
    i = 1
    while i < len(children):
        op = str(children[i])
        right = children[i + 1]
        node = BinOp(op=op, left=node, right=right)
        i += 2
    return node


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

    def number(self, children):
        value, width = parse_number_literal(str(children[0]))
        return Number(value=value, width=width)

    def signal_ref(self, children):
        return SignalRef(name=str(children[0]))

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
        msb_tok, lsb_tok = children
        return (int(msb_tok), int(lsb_tok))

    def port(self, children):
        direction = children[0]
        range_val = None
        name = None
        for child in children[1:]:
            if isinstance(child, tuple):
                range_val = child
            elif child is not None:
                name = str(child)
        msb, lsb = range_val if range_val is not None else (0, 0)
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
            if isinstance(child, tuple) and len(child) == 2 and all(isinstance(v, int) for v in child):
                range_val = child
            elif isinstance(child, list):
                decls = child
        msb, lsb = range_val if range_val is not None else (0, 0)
        scalar_names: list[str] = []
        memories: list[MemoryDecl] = []
        for decl in decls:
            if decl[0] == "scalar":
                scalar_names.append(decl[1])
            else:
                first_index, last_index = decl[2]
                memories.append(
                    MemoryDecl(
                        name=decl[1],
                        msb=msb,
                        lsb=lsb,
                        first_index=first_index,
                        last_index=last_index,
                    )
                )
        if memories and scalar_names:
            raise ValueError("scalar宣言とmemory宣言の混在は未対応です")
        return memories[0] if memories else NetDecl(names=scalar_names, msb=msb, lsb=lsb)

    def net_assign_decl(self, children):
        range_val = None
        name = None
        expr = children[-1]
        for child in children[:-1]:
            if isinstance(child, tuple):
                range_val = child
            elif child is not None:
                name = str(child)
        msb, lsb = range_val if range_val is not None else (0, 0)
        return ("decl_assign", NetDecl(names=[name], msb=msb, lsb=lsb), Assign(target=name, expr=expr))

    def assign_stmt(self, children):
        target_tok, expr = children
        return Assign(target=str(target_tok), expr=expr)

    # ---- always_ff/手続き文 ----
    def posedge(self, children):
        return "posedge"

    def negedge(self, children):
        return "negedge"

    def stmt_block(self, children):
        return list(children)

    def lvalue(self, children):
        return LValue(name=str(children[0]), indexes=list(children[1:]))

    def nonblocking_assign(self, children):
        target = children[0]
        expr = children[-1]
        return NonblockingAssign(target=target, expr=expr)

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

    # ---- パラメータ/インスタンス ----
    def header_param(self, children):
        name_tok = children[-2]
        expr = children[-1]
        if not isinstance(expr, Number):
            raise ValueError("parameter値は定数リテラルのみサポートします")
        return ParamDecl(name=str(name_tok), value=expr.value)

    def header_param_list(self, children):
        return list(children)

    def parameter_header(self, children):
        return list(children[0]) if children else []

    def parameter_decl(self, children):
        name_tok = children[-2]
        expr = children[-1]
        if not isinstance(expr, Number):
            raise ValueError("parameter/localparam値は定数リテラルのみサポートします")
        return ParamDecl(name=str(name_tok), value=expr.value)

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
        name_tok, value_tok = children
        return (str(name_tok), int(value_tok))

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
        parameters: dict[str, int] = {param.name: param.value for param in header_params}
        instances: list[Instance] = []
        for child in items:
            if isinstance(child, NetDecl):
                nets.append(child)
            elif isinstance(child, MemoryDecl):
                memories.append(child)
            elif isinstance(child, tuple) and child[0] == "decl_assign":
                nets.append(child[1])
                assigns.append(child[2])
            elif isinstance(child, Assign):
                assigns.append(child)
            elif isinstance(child, AlwaysFF):
                always_blocks.append(child)
            elif isinstance(child, ParamDecl):
                parameters[child.name] = child.value
            elif isinstance(child, Instance):
                instances.append(child)
        return Module(
            name=str(name_tok),
            ports=ports,
            nets=nets,
            memories=memories,
            assigns=assigns,
            always_blocks=always_blocks,
            parameters=parameters,
            instances=instances,
        )

    def start(self, children):
        return {module.name: module for module in children}


_parser = Lark(_GRAMMAR_PATH.read_text(encoding="utf-8"), parser="lalr")


def parse_source(source: str) -> dict[str, Module]:
    """ソース内の全モジュール定義をパースし、モジュール名->Moduleの辞書を返す。"""
    tree = _parser.parse(source)
    return HdlTransformer().transform(tree)


def parse_module(source: str) -> Module:
    """単一モジュールのソース用の互換用ヘルパー。複数モジュールがあれば最初の1つを返す。"""
    modules = parse_source(source)
    return next(iter(modules.values()))
