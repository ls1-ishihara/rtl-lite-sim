"""rtl_lite_sim フェーズ1: AIエージェント/テストベンチから使うSimulator API。"""
from __future__ import annotations

from .ast_nodes import Assign, Module
from .evaluator import evaluate_combinational, topo_sort
from .parser import parse_module


class Simulator:
    """単一モジュール・組み合わせ回路(assignのみ)を評価するフェーズ1シミュレータ。"""

    def __init__(self) -> None:
        self.module: Module | None = None
        self._widths: dict[str, int] = {}
        self._assign_map: dict[str, Assign] = {}
        self._order: list[str] = []
        self._inputs: dict[str, int] = {}
        self._outputs: dict[str, int] = {}

    def load(self, source: str) -> None:
        module = parse_module(source)
        widths: dict[str, int] = {port.name: port.width for port in module.ports}
        for net in module.nets:
            for name in net.names:
                widths[name] = net.width
        assign_map = {assign.target: assign for assign in module.assigns}

        self.module = module
        self._widths = widths
        self._assign_map = assign_map
        self._order = topo_sort(assign_map)
        self._inputs = {
            port.name: 0 for port in module.ports if port.direction == "input"
        }
        self._outputs = {}

    def set(self, name: str, value: int) -> None:
        if name not in self._inputs:
            raise KeyError(f"'{name}' は入力ポートではありません")
        self._inputs[name] = value & ((1 << self._widths[name]) - 1)

    def eval(self) -> dict[str, int]:
        self._outputs = evaluate_combinational(
            self._assign_map, self._order, self._widths, self._inputs
        )
        return dict(self._outputs)

    def get(self, name: str) -> int:
        if name in self._inputs:
            return self._inputs[name]
        if name in self._outputs:
            return self._outputs[name]
        raise KeyError(f"未知の信号です: {name}")

    def width_of(self, name: str) -> int:
        return self._widths[name]
