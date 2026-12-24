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
class Clog2:
    """$clog2(式): 32 ビット整数。0 と 1 は 0。"""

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


Expr = Number | SignalRef | BinOp | UnaryOp | ReductionOp | SignedCast | UnsignedCast | Clog2 | Ternary | Concat | Replication | BitSelect | PartSelect | IndexedPartSelect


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
    # 非同期リセット（always @(posedge clk or negedge rst_n) の rst_n 側）。(エッジ, 信号名) の並び
    async_resets: list[tuple[str, str]] = field(default_factory=list)


@dataclass
class AlwaysComb:
    body: list[Stmt]


@dataclass
class ParamDecl:
    name: str
    value: int
    range_expr: RangeExpr | None = None  # parameter [7:0] P = ... の宣言範囲
    is_integer: bool = False  # parameter integer P = ...


@dataclass
class Instance:
    module_name: str
    instance_name: str
    param_overrides: dict[str, int] = field(default_factory=dict)
    # port名 -> 接続先（識別子 / サイズなし定数 / それ以外の式）。`.port()` の未接続は含めない
    connections: dict[str, str | int | Expr] = field(default_factory=dict)
    # #(.P(式)) の式の幅（サイズなし定数は None）。範囲・型なしのパラメータはこの幅を引き継ぐ
    param_override_widths: dict[str, int | None] = field(default_factory=dict)
    # 位置指定接続 `m u(a, , b)` の並び（空の接続は None）。None なら名前付き接続（connections）を使う。
    # 子モジュールのポート順への対応付けは resolve_connections で行う
    positional: list[str | int | Expr | None] | None = None

    def resolve_connections(self, child: "Module") -> dict[str, str | int | Expr]:
        """port名 -> 接続先。位置指定接続は child のポート順に対応付け、空の接続は除く。"""
        if self.positional is None:
            return self.connections
        if len(self.positional) > len(child.ports):
            raise ValueError(
                f"インスタンス {self.instance_name} の位置指定接続が {len(self.positional)} 個あり、"
                f"モジュール {child.name} のポート数 {len(child.ports)} を超えています"
            )
        return {port.name: value for port, value in zip(child.ports, self.positional) if value is not None}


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
    param_widths: dict[str, int] = field(default_factory=dict)  # パラメータのビット幅（宣言範囲・値の式から決める）
    _builder: Callable[..., "Module"] | None = field(default=None, compare=False, repr=False)
    _specializations: dict = field(default_factory=dict, compare=False, repr=False)

    def specialize(self, overrides: dict[str, int], widths: dict[str, int | None] | None = None) -> "Module":
        """パラメータ上書き(#(...))を反映して再構築したModuleを返す（generate・ビット幅も再評価）。

        widths は上書き式の幅（Instance.param_override_widths。サイズなし定数は None）。範囲・型なしの
        パラメータはこの幅になる。widths を省略した上書き（CLI の --param など）は既定値の式の幅を保つ。
        上書きが無い、または既定値・既定幅と同じ場合は自身を返す。
        """

        def width_changed(name: str, value: int) -> bool:
            if widths is None:
                return False
            width = widths.get(name)
            effective = width if width is not None else max(32, value.bit_length())
            return effective != self.param_widths.get(name, 32)

        relevant = {
            name: value
            for name, value in overrides.items()
            if name in self.parameters and (self.parameters[name] != value or width_changed(name, value))
        }
        if not relevant or self._builder is None:
            return self
        relevant_widths = None if widths is None else {name: widths.get(name) for name in relevant}
        key = (tuple(sorted(relevant.items())), None if relevant_widths is None else tuple(sorted(relevant_widths.items())))
        if key not in self._specializations:
            self._specializations[key] = self._builder(relevant, relevant_widths)
        return self._specializations[key]
