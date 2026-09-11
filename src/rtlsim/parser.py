"""rtl_lite_sim フェーズ1: latkの文法(grammar.lark)からASTへ変換するパーサー。"""
from __future__ import annotations

from pathlib import Path

from lark import Lark, Transformer

from .ast_nodes import (
    Assign,
    BinOp,
    BitSelect,
    Concat,
    Module,
    NetDecl,
    Number,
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

    def module(self, children):
        name_tok, port_list_val, *items = children
        ports: list[Port] = port_list_val if port_list_val is not None else []
        nets: list[NetDecl] = []
        assigns: list[Assign] = []
        for child in items:
            if isinstance(child, NetDecl):
                nets.append(child)
            elif isinstance(child, Assign):
                assigns.append(child)
        return Module(name=str(name_tok), ports=ports, nets=nets, assigns=assigns)

    def start(self, children):
        return children[0]


_parser = Lark(_GRAMMAR_PATH.read_text(encoding="utf-8"), parser="lalr")


def parse_module(source: str) -> Module:
    tree = _parser.parse(source)
    return HdlTransformer().transform(tree)
