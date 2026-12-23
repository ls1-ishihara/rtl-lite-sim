"""rtl_lite_sim: AIエージェント/テストベンチから使うSimulator API。"""
from __future__ import annotations

import json

from .ast_nodes import AlwaysComb, AlwaysFF, Assign, Module, SignalRef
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

_ASYNC_RESET_PASSES = 8  # 非同期リセットの適用と組み合わせ再評価を繰り返す上限（通常は2回で収束する）
_WAVEJSON_FOOT = "列 n = エッジ n の後の 1 周期（tick 番号）。バスは 16 進"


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
        self._async_blocks: list[AlwaysFF] = []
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
        self._async_blocks = [block for block in module.always_blocks if block.async_resets]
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
        """クロックを進めずに、現在の入力・レジスタ値から組み合わせ回路を再評価する。

        非同期リセット（always @(posedge clk or negedge rst_n) など）が有効レベルなら、ここでレジスタへ反映する。
        """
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
            self._apply_pending(pending)
            self._cycle += 1
            self._outputs = self._eval_combinational()
            self._record_waveform()
        return dict(self._outputs)

    def _apply_pending(self, pending: dict) -> None:
        for key, value in pending.items():
            target_env = {**self._regs, **self._memories}
            _apply_lvalue_key(target_env, key, value, self._widths)
            for name in self._regs:
                self._regs[name] = target_env[name]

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
        env = self._eval_comb_once()
        for _ in range(_ASYNC_RESET_PASSES):
            pending: dict = {}
            for block in self._async_blocks:
                if any((env[signal] & 1) == (1 if edge == "posedge" else 0) for edge, signal in block.async_resets):
                    exec_stmts(block.body, dict(env), self._widths, pending)
            if not pending:
                break
            memories = {key[1] for key in pending if isinstance(key, tuple) and key[0].startswith("mem")}
            before = (dict(self._regs), {name: list(self._memories[name]) for name in memories})
            self._apply_pending(pending)
            if before == (self._regs, {name: self._memories[name] for name in memories}):
                break
            env = self._eval_comb_once()
        return env

    def _eval_comb_once(self) -> dict:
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

    def export_wavejson(
        self,
        signals: list[str | tuple[str, str]] | None = None,
        *,
        start: int = 0,
        end: int | None = None,
        title: str | None = None,
        labels: dict[str, dict[int, str]] | None = None,
        hscale: int = 1,
        clock: str = "clk",
    ) -> dict:
        """周期 start..end を WaveDrom のタイミングチャート形式（WaveJSON の dict）で返す。

        周期 n はエッジ n とエッジ n+1 の間（周期 0 は最初の tick の前）で、値はエッジ n+1 の直前
        （pre_edge_waveform() の cycle n+1）を使う。エッジ n+1 で取り込まれる入力と、エッジ n で更新された
        レジスタが同じ列に並ぶ。end の上限は tick 回数 - 1（省略時は上限）。
        signals の要素は信号名または (表示名, 信号名)。省略時はクロック以外のトップのポート（宣言順）。
        1ビットは 0/1、多ビットは16進ラベルのバスにする。labels は {信号名: {値: 表示文字}} で表示を置き換える。
        clock は先頭に置くクロック行の表示名。
        """
        ticks = len(self._pre_edge_waveform)
        if ticks == 0:
            raise ValueError("export_wavejson() は tick() を1回以上実行してから呼び出してください")
        end = ticks - 1 if end is None else end
        if not 0 <= start <= end <= ticks - 1:
            raise ValueError(f"周期の範囲は 0 <= start <= end <= {ticks - 1} で指定してください（start={start}, end={end}）")
        if signals is None:
            clocks = self._clock_roots()
            signals = [port.name for port in self.module.ports if port.name not in clocks]
        lanes_spec = [(item, item) if isinstance(item, str) else (item[0], item[1]) for item in signals]
        for _, name in lanes_spec:
            if name not in self._widths or name in self._memory_widths:
                raise KeyError(f"未知の信号です: {name}")

        state: dict[str, int] = {}
        columns: list[dict[str, int]] = []
        for period, entry in enumerate(self._pre_edge_waveform[: end + 1]):
            state.update(entry["changes"])
            if period >= start:
                columns.append({name: state.get(name, 0) for _, name in lanes_spec})

        lanes: list[dict] = [{"name": clock, "wave": "p" + "." * (end - start)}]
        for shown, name in lanes_spec:
            width = self._widths[name]
            wave: list[str] = []
            data: list[str] = []
            previous = None
            for column in columns:
                value = column[name]
                if value == previous:
                    wave.append(".")
                elif width == 1:
                    wave.append(str(value))
                else:
                    wave.append("=")
                    text = (labels or {}).get(name, {}).get(value)
                    data.append(text if text is not None else f"{value:x}")
                previous = value
            lane = {"name": shown, "wave": "".join(wave)}
            if data:
                lane["data"] = data
            lanes.append(lane)
        head = {"tick": start} if title is None else {"text": title, "tick": start}
        return {"signal": lanes, "head": head, "foot": {"text": _WAVEJSON_FOOT}, "config": {"hscale": hscale}}

    def _clock_roots(self) -> set[str]:
        """always ブロックのクロック信号を、単純な接続（assign a = b）をたどって根の信号名まで戻した集合。"""
        roots: set[str] = set()
        for block in self._always_blocks:
            name = block.clock_signal
            seen: set[str] = set()
            while name in self._assign_map and name not in seen:
                assign = self._assign_map[name]
                if assign.lhs is not None or not isinstance(assign.expr, SignalRef):
                    break
                seen.add(name)
                name = assign.expr.name
            roots.add(name)
        return roots

    def ascii_waveform(self, signals: list[str] | None = None) -> str:
        """波形ログを追加ツール不要で確認できるテキスト表形式へ変換する。"""
        widths = {name: width for name, width in self._widths.items() if name not in self._memory_widths}
        return to_ascii_waveform(widths, self._waveform, signals=signals)
