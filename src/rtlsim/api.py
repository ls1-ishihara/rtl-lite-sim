"""rtl_lite_sim: AIエージェント/テストベンチから使うSimulator API。"""
from __future__ import annotations

import json

from .ast_nodes import AlwaysComb, AlwaysFF, Assign, Module
from .elaborate import flatten
from .evaluator import (
    MultipleDriversError,
    _apply_lvalue_key,
    collect_blocking_targets,
    collect_assign_targets,
    evaluate_combinational,
    exec_comb_stmts,
    exec_stmts,
    merge_assigns,
    topo_sort,
)
from .parser import parse_source
from .waveform_export import to_ascii_waveform, to_vcd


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
        self._always_comb_blocks: list[AlwaysComb] = []
        self._regs: dict[str, int] = {}
        self._reg_widths: dict[str, int] = {}
        self._memories: dict[str, list[int]] = {}
        self._memory_widths: dict[str, int] = {}
        self._cycle: int = 0
        self._waveform: list[dict] = []
        self._pre_edge_waveform: list[dict] = []
        self._last_pre_edge: dict[str, int] = {}
        self._last_snapshot: dict[str, int] = {}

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
        memory_names = {memory.name for memory in module.memories}
        for memory in module.memories:
            widths[memory.name] = memory.width
        lhs_memories = sorted(
            {assign.target for assign in module.assigns if assign.lhs is not None and assign.target in memory_names}
        )
        if lhs_memories:
            raise ValueError(f"メモリ要素へのassignは未対応です: {lhs_memories}")
        assign_map = merge_assigns(module.assigns, widths)

        reg_targets: set[str] = set()
        for block in module.always_blocks:
            reg_targets |= collect_assign_targets(block.body)
        comb_targets: set[str] = set()
        for block in module.always_comb_blocks:
            comb_targets |= collect_blocking_targets(block.body)
        overlap = reg_targets & assign_map.keys()
        if overlap:
            raise MultipleDriversError(
                f"assignとalways_ffの両方から駆動されている信号があります: {sorted(overlap)}"
            )
        comb_overlap = comb_targets & assign_map.keys()
        if comb_overlap:
            raise MultipleDriversError(
                f"assignとalways_combの両方から駆動されている信号があります: {sorted(comb_overlap)}"
            )
        missing = [name for name in reg_targets | comb_targets if name not in widths]
        if missing:
            raise KeyError(f"未宣言の信号が手続きブロック内で駆動されています: {sorted(missing)}")

        self.module = module
        self._widths = widths
        self._assign_map = assign_map
        self._order = topo_sort(assign_map)
        self._inputs = {
            port.name: 0 for port in module.ports if port.direction == "input"
        }
        self._always_blocks = module.always_blocks
        self._always_comb_blocks = module.always_comb_blocks
        self._regs = {name: 0 for name in reg_targets if name not in memory_names}
        self._reg_widths = {name: widths[name] for name in self._regs}
        self._memories = {
            memory.name: [0 for _ in range(memory.depth)] for memory in module.memories
        }
        self._memory_widths = {memory.name: memory.width for memory in module.memories}
        self._outputs = self._eval_combinational()
        self._cycle = 0
        self._last_snapshot = self._full_state()
        self._waveform = [{"cycle": 0, "changes": dict(self._last_snapshot)}]
        self._pre_edge_waveform = []
        self._last_pre_edge = {}

    def set(self, name: str, value: int) -> None:
        if name not in self._inputs:
            raise KeyError(f"'{name}' は入力ポートではありません")
        self._inputs[name] = value & ((1 << self._widths[name]) - 1)

    def eval(self) -> dict[str, int]:
        """クロックを進めずに、現在の入力・レジスタ値から組み合わせ回路を再評価する。"""
        self._outputs = self._eval_combinational()
        return dict(self._outputs)

    def tick(self, n: int = 1) -> dict[str, int]:
        """クロックエッジをn回進める（単一クロックドメイン前提）。always_ffを実行しレジスタを更新し、
        1クロックごとに波形ログに変化差分を記録する。
        """
        for _ in range(n):
            full_env = self._eval_combinational()
            self._record_pre_edge(full_env)
            pending: dict[str, int] = {}
            for block in self._always_blocks:
                exec_stmts(block.body, full_env, self._widths, pending)
            for key, value in pending.items():
                target_env = {**self._regs, **self._memories}
                _apply_lvalue_key(target_env, key, value, self._widths)
                for name in self._regs:
                    self._regs[name] = target_env[name]
            self._cycle += 1
            self._outputs = self._eval_combinational()
            self._record_waveform()
        return dict(self._outputs)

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

    # ---- AIエージェント向けAPI(フェーズ4) ----

    def _full_state(self) -> dict[str, int]:
        state = {**self._inputs, **self._regs, **self._outputs}
        return {name: value for name, value in state.items() if isinstance(value, int)}

    def _eval_base_env(self) -> dict:
        env = {name: 0 for name in self._widths if name not in self._memory_widths}
        env.update(self._inputs)
        env.update(self._regs)
        env.update(self._memories)
        return env

    def _eval_combinational(self) -> dict:
        env = evaluate_combinational(
            self._assign_map, self._order, self._widths, self._eval_base_env()
        )
        for block in self._always_comb_blocks:
            exec_comb_stmts(block.body, env, self._widths)
        env = evaluate_combinational(self._assign_map, self._order, self._widths, env)
        return env

    def _record_waveform(self) -> None:
        current = self._full_state()
        changes = {
            name: value
            for name, value in current.items()
            if self._last_snapshot.get(name) != value
        }
        if changes:
            self._waveform.append({"cycle": self._cycle, "changes": changes})
        self._last_snapshot = current

    def waveform(self) -> list[dict]:
        """サイクルごとの信号変化差分のリストを返す（[{"cycle": int, "changes": {信号名: 値}}]）。"""
        return [dict(entry, changes=dict(entry["changes"])) for entry in self._waveform]

    def _record_pre_edge(self, env: dict) -> None:
        state = {**self._inputs, **self._regs, **env}
        state = {name: value for name, value in state.items() if isinstance(value, int)}
        changes = {name: value for name, value in state.items() if self._last_pre_edge.get(name) != value}
        self._pre_edge_waveform.append({"cycle": self._cycle + 1, "changes": changes})
        self._last_pre_edge = state

    def pre_edge_waveform(self) -> list[dict]:
        """各tickのクロックエッジ直前（入力設定後・レジスタ更新前）の値を、waveform()と同形式の差分で返す。

        cycleは「これから来るエッジ番号」。edge直前のvalid/ready成立（受理）はここでのみ観測できる。
        waveform()はエッジ後の値なので、応答readyが立つ周期でvalidが既に落ち、受理を取りこぼす。
        """
        return [dict(entry, changes=dict(entry["changes"])) for entry in self._pre_edge_waveform]

    def export_waveform_json(self, *, indent: int | None = None) -> str:
        """波形ログをJSON文字列として返す。AIエージェントの解析入力用。"""
        return json.dumps(self._waveform, ensure_ascii=False, indent=indent)

    def signal_info(self) -> dict[str, dict]:
        """全信号の種別(input/output/net/register)とビット幅を返す。テストベンチ自動生成の事前調査用。"""
        info: dict[str, dict] = {}
        for port in self.module.ports:
            kind = "register" if port.name in self._reg_widths else port.direction
            info[port.name] = {"kind": kind, "width": port.width}
        for name, width in self._widths.items():
            if name in info:
                continue
            if name in self._memory_widths:
                info[name] = {"kind": "memory", "width": width, "depth": len(self._memories[name])}
            else:
                kind = "register" if name in self._reg_widths else "net"
                info[name] = {"kind": kind, "width": width}
        return info

    def expect(self, name: str, value: int, message: str | None = None) -> dict:
        """信号の現在値を期待値と比較し、構造化された判定結果を返す。"""
        actual = self.get(name)
        result = {
            "cycle": self._cycle,
            "signal": name,
            "expected": value,
            "actual": actual,
            "passed": actual == value,
        }
        if message is not None:
            result["message"] = message
        return result

    def export_vcd(self, *, timescale: str = "1ns") -> str:
        """波形ログをVCD(Value Change Dump)形式の文字列として返す。GTKWave等で可視化できる。"""
        widths = {name: width for name, width in self._widths.items() if name not in self._memory_widths}
        return to_vcd(widths, self._waveform, timescale=timescale)

    def ascii_waveform(self, signals: list[str] | None = None) -> str:
        """波形ログを追加ツール不要で確認できるテキスト表形式へ変換する。"""
        widths = {name: width for name, width in self._widths.items() if name not in self._memory_widths}
        return to_ascii_waveform(widths, self._waveform, signals=signals)
