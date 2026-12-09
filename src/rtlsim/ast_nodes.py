"""rtl_lite_sim フェーズ1のAST定義（組み合わせ回路: assignのみ）。"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable


# ---- 式(Expr)ノード ----

@dataclass
class Number:
    value: int
    width: int | None  # サイズなしリテラルはNone
    xmask: int = 0  # x桁のビット位置（casexのワイルドカード）
    zmask: int = 0  # z/?桁のビット位置（casez/casexのワイルドカード）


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
    # パラメータ依存の幅はモジュール構築時（インスタンスごと）に解決するため、元の範囲式を保持する
    range_expr: RangeExpr | None = field(default=None, compare=False, repr=False)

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
    target: str  # 駆動する信号名（左辺が連結なら先頭要素の信号名）
    expr: Expr
    # 左辺がビット選択・部分選択・連結の場合のみ設定する（添字はモジュール構築時に定数へ畳み込む）
    lhs: Lhs | None = None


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
    kind: str = "case"  # "case" | "casez" | "casex"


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
    # port名 -> 接続先（識別子 / サイズなし定数 / それ以外の式）。`.port()` の未接続は含めない
    connections: dict[str, str | int | Expr] = field(default_factory=dict)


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
    _builder: Callable[[dict[str, int]], "Module"] | None = field(default=None, compare=False, repr=False)
    _specializations: dict = field(default_factory=dict, compare=False, repr=False)

    def specialize(self, overrides: dict[str, int]) -> "Module":
        """パラメータ上書き(#(...))を反映して再構築したModuleを返す（generate・ビット幅も再評価）。

        上書きが無い、または既定値と同じ場合は自身を返す。
        """
        relevant = {
            name: value
            for name, value in overrides.items()
            if name in self.parameters and self.parameters[name] != value
        }
        if not relevant or self._builder is None:
            return self
        key = tuple(sorted(relevant.items()))
        if key not in self._specializations:
            self._specializations[key] = self._builder(relevant)
        return self._specializations[key]
