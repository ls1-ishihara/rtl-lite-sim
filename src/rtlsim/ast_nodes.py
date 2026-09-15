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
class ReductionOp:
    op: str
    operand: "Expr"


@dataclass
class SignedCast:
    operand: "Expr"


@dataclass
class UnsignedCast:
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


@dataclass
class IndexedPartSelect:
    base: "Expr"
    index: "Expr"
    width: "Expr"
    direction: str  # "+:" | "-:"


Expr = Number | SignalRef | BinOp | UnaryOp | ReductionOp | SignedCast | UnsignedCast | Ternary | Concat | Replication | BitSelect | PartSelect | IndexedPartSelect


@dataclass
class RangeExpr:
    msb: Expr
    lsb: Expr


@dataclass
class LValue:
    name: str
    indexes: list[Expr] = field(default_factory=list)


@dataclass
class ConcatLValue:
    parts: list["Lhs"]


Lhs = LValue | ConcatLValue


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
class MemoryDecl:
    name: str
    msb: int
    lsb: int
    first_index: int
    last_index: int

    @property
    def width(self) -> int:
        return self.msb - self.lsb + 1

    @property
    def depth(self) -> int:
        return abs(self.last_index - self.first_index) + 1


@dataclass
class Assign:
    target: str
    expr: Expr


# ---- 手続き文(always_ff内)ノード ----

@dataclass
class NonblockingAssign:
    target: Lhs
    expr: Expr


@dataclass
class BlockingAssign:
    target: Lhs
    expr: Expr


@dataclass
class IfStmt:
    cond: Expr
    then_stmts: list["Stmt"]
    else_stmts: list["Stmt"]


@dataclass
class CaseItem:
    values: list[Expr] | None  # Noneはdefault節
    stmts: list["Stmt"]


@dataclass
class CaseStmt:
    selector: Expr
    items: list[CaseItem]


@dataclass
class ForStmt:
    init: BlockingAssign
    cond: Expr
    update: BlockingAssign
    body: list["Stmt"]


Stmt = NonblockingAssign | BlockingAssign | IfStmt | CaseStmt | ForStmt


@dataclass
class AlwaysFF:
    clock_signal: str
    clock_edge: str  # "posedge" | "negedge"
    body: list[Stmt]


@dataclass
class AlwaysComb:
    body: list[Stmt]


@dataclass
class ParamDecl:
    name: str
    value: int


@dataclass
class Instance:
    module_name: str
    instance_name: str
    param_overrides: dict[str, int] = field(default_factory=dict)
    connections: dict[str, str | int] = field(default_factory=dict)  # port名 -> 接続先(識別子 or 定数)


@dataclass
class Module:
    name: str
    ports: list[Port] = field(default_factory=list)
    nets: list[NetDecl] = field(default_factory=list)
    memories: list[MemoryDecl] = field(default_factory=list)
    assigns: list[Assign] = field(default_factory=list)
    always_blocks: list[AlwaysFF] = field(default_factory=list)
    always_comb_blocks: list[AlwaysComb] = field(default_factory=list)
    parameters: dict[str, int] = field(default_factory=dict)
    instances: list[Instance] = field(default_factory=list)
