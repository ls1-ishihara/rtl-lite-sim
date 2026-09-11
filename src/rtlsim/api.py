"""rtl_lite_sim: AIエージェント/テストベンチから使うSimulator API。"""
from __future__ import annotations

from .ast_nodes import AlwaysFF, Assign, Module
from .elaborate import flatten
from .evaluator import (
    MultipleDriversError,
    collect_assign_targets,
    evaluate_combinational,
    exec_stmts,
    topo_sort,
)
from .parser import parse_source


class Simulator:
    """モジュール階層を含むRTLを評価するシミュレータ(組み合わせ回路+レジスタ+階層)。"""

    def __init__(self) -> None:
        self.module: Module | None = None
        self._widths: dict[str, int] = {}
        self._assign_map: dict[str, Assign] = {}
        self._order: list[str] = []
        self._inputs: dict[str, int] = {}
        self._outputs: dict[str, int] = {}
        self._always_blocks: list[AlwaysFF] = []
        self._regs: dict[str, int] = {}
        self._reg_widths: dict[str, int] = {}

    def load(self, source: str, top: str | None = None) -> None:
        modules = parse_source(source)
        if top is None:
            if "top" in modules:
                top = "top"
            elif len(modules) == 1:
                top = next(iter(modules))
            else:
                raise ValueError(
                    "モジュールが複数定義されています。Simulator.load(source, top='モジュール名') "
                    "でトップモジュールを指定してください"
                )
        module = flatten(modules, top)

        widths: dict[str, int] = {port.name: port.width for port in module.ports}
        for net in module.nets:
            for name in net.names:
                widths[name] = net.width
        assign_map = {assign.target: assign for assign in module.assigns}

        reg_targets: set[str] = set()
        for block in module.always_blocks:
            reg_targets |= collect_assign_targets(block.body)
        overlap = reg_targets & assign_map.keys()
        if overlap:
            raise MultipleDriversError(
                f"assignとalways_ffの両方から駆動されている信号があります: {sorted(overlap)}"
            )
        missing = [name for name in reg_targets if name not in widths]
        if missing:
            raise KeyError(f"未宣言の信号がalways_ff内で駆動されています: {sorted(missing)}")

        self.module = module
        self._widths = widths
        self._assign_map = assign_map
        self._order = topo_sort(assign_map)
        self._inputs = {
            port.name: 0 for port in module.ports if port.direction == "input"
        }
        self._always_blocks = module.always_blocks
        self._regs = {name: 0 for name in reg_targets}
        self._reg_widths = {name: widths[name] for name in reg_targets}
        self._outputs = evaluate_combinational(
            self._assign_map, self._order, self._widths, {**self._inputs, **self._regs}
        )

    def set(self, name: str, value: int) -> None:
        if name not in self._inputs:
            raise KeyError(f"'{name}' は入力ポートではありません")
        self._inputs[name] = value & ((1 << self._widths[name]) - 1)

    def eval(self) -> dict[str, int]:
        """クロックを進めずに、現在の入力・レジスタ値から組み合わせ回路を再評価する。"""
        self._outputs = evaluate_combinational(
            self._assign_map, self._order, self._widths, {**self._inputs, **self._regs}
        )
        return dict(self._outputs)

    def tick(self, n: int = 1) -> dict[str, int]:
        """クロックエッジをn回進める（単一クロックドメイン前提）。always_ffを実行しレジスタを更新する。"""
        for _ in range(n):
            full_env = evaluate_combinational(
                self._assign_map, self._order, self._widths, {**self._inputs, **self._regs}
            )
            pending: dict[str, int] = {}
            for block in self._always_blocks:
                exec_stmts(block.body, full_env, self._widths, pending)
            for name, value in pending.items():
                self._regs[name] = value & ((1 << self._reg_widths[name]) - 1)
        return self.eval()

    def get(self, name: str) -> int:
        if name in self._inputs:
            return self._inputs[name]
        if name in self._regs:
            return self._regs[name]
        if name in self._outputs:
            return self._outputs[name]
        raise KeyError(f"未知の信号です: {name}")

    def width_of(self, name: str) -> int:
        return self._widths[name]
