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
        text = str(children[0])
        if "'" in text:
            size_str, rest = text.split("'", 1)
            base_char = rest[0].lower()
            digits = rest[1:].replace("_", "")
            base_map = {"b": 2, "h": 16, "d": 10, "o": 8}
            value = int(digits, base_map[base_char])
            width = int(size_str)
        else:
            value = int(text)
            width = None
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
        base, msb_tok, lsb_tok = children
        return PartSelect(base=base, msb=int(msb_tok), lsb=int(lsb_tok))

    # ---- 宣言 ----
    def input_dir(self, children):
        return "input"

    def output_dir(self, children):
        return "output"

    def range(self, children):
        msb_tok, lsb_tok = children
        return (int(msb_tok), int(lsb_tok))

    def port(self, children):
        direction, range_val, name_tok = children
        msb, lsb = range_val if range_val is not None else (0, 0)
        return Port(name=str(name_tok), direction=direction, msb=msb, lsb=lsb)

    def port_list(self, children):
        return list(children)

    def name_list(self, children):
        return [str(tok) for tok in children]

    def net_decl(self, children):
        range_val, names = children
        msb, lsb = range_val if range_val is not None else (0, 0)
        return NetDecl(names=names, msb=msb, lsb=lsb)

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

    def nonblocking_assign(self, children):
        target_tok = children[0]
        expr = children[-1]
        return NonblockingAssign(target=str(target_tok), expr=expr)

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
    def parameter_decl(self, children):
        name_tok, value_tok = children
        return ParamDecl(name=str(name_tok), value=int(value_tok))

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
        name_tok, port_list_val, *items = children
        ports: list[Port] = port_list_val if port_list_val is not None else []
        nets: list[NetDecl] = []
        assigns: list[Assign] = []
        always_blocks: list[AlwaysFF] = []
        parameters: dict[str, int] = {}
        instances: list[Instance] = []
        for child in items:
            if isinstance(child, NetDecl):
                nets.append(child)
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
