"""rtl_lite_sim フェーズ1のAST定義（組み合わせ回路: assignのみ）。"""
from __future__ import annotations

from dataclasses import dataclass, field


# ---- 式(Expr)ノード ----

@dataclass
class Number:
    value: int
    width: int | None  # サイズなしリテラルはNone


@dataclass
class SignalRef:
    name: str


@dataclass
class BinOp:
    op: str
    left: "Expr"
    right: "Expr"


@dataclass
class UnaryOp:
    op: str
    operand: "Expr"


@dataclass
class Ternary:
    cond: "Expr"
    then_expr: "Expr"
    else_expr: "Expr"


@dataclass
class Concat:
    parts: list["Expr"]


@dataclass
class Replication:
    count: "Expr"
    parts: list["Expr"]


@dataclass
class BitSelect:
    base: "Expr"
    index: "Expr"


@dataclass
class PartSelect:
    base: "Expr"
    msb: int
    lsb: int


Expr = Number | SignalRef | BinOp | UnaryOp | Ternary | Concat | Replication | BitSelect | PartSelect


# ---- 宣言ノード ----

@dataclass
class Port:
    name: str
    direction: str  # "input" | "output"
    msb: int
    lsb: int

    @property
    def width(self) -> int:
        return self.msb - self.lsb + 1


@dataclass
class NetDecl:
    names: list[str]
    msb: int
    lsb: int

    @property
    def width(self) -> int:
        return self.msb - self.lsb + 1


@dataclass
class Assign:
    target: str
    expr: Expr


@dataclass
class Module:
    name: str
    ports: list[Port] = field(default_factory=list)
    nets: list[NetDecl] = field(default_factory=list)
    assigns: list[Assign] = field(default_factory=list)
