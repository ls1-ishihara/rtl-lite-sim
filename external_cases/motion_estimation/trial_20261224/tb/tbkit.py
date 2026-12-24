"""Python テストベンチの共通部品。

- Bench: Simulator を包み、tick ごとに入力ベクトルを記録する。記録から CLI 再現用のシナリオ JSON を作る。
- run_me: 元の ME_tb.v と同じ手順（リセット → 2 つのメモリへ同時書き込み → 2 周期後に me_enable）で 1 回動かす。
"""
from __future__ import annotations

from rtlsim import Simulator

SW_DEPTH = 961
RB_DEPTH = 256


class Bench:
    def __init__(self, source: str, top: str = "MotionEstimationTop") -> None:
        self.sim = Simulator()
        self.sim.load(source, top=top)
        self.top = top
        info = self.sim.signal_info()
        self.input_names = [name for name, item in info.items() if item["kind"] == "input"]
        self.current = {name: 0 for name in self.input_names}
        self.rows: list[dict[str, int]] = []
        self.cycle = 0

    def set(self, **values: int) -> None:
        for name, value in values.items():
            self.sim.set(name, value)
            self.current[name] = self.sim.get(name)

    def get(self, name: str) -> int:
        return self.sim.get(name)

    def tick(self, count: int = 1) -> None:
        for _ in range(count):
            self.rows.append(dict(self.current))
            self.sim.tick(1)
            self.cycle += 1

    def scenario(self, description: str, expect: dict[str, int]) -> dict:
        """記録した入力列を、rtlsim run で同じ波形を再現できるシナリオ JSON にする。

        入力が変わる区間は table、同じ入力が続く区間は tick にまとめる。期待値は最後の tick 直後の値。
        """
        columns = [n for n in self.input_names if n != "in_clk"]
        steps: list[dict] = []
        table_rows: list[list[int]] = []
        previous: dict[str, int] = {n: 0 for n in columns}
        index = 0
        while index < len(self.rows):
            row = self.rows[index]
            run = 1
            while index + run < len(self.rows) and self.rows[index + run] == row:
                run += 1
            if run >= 8:
                if table_rows:
                    steps.append({"table": {"columns": columns, "rows": table_rows}})
                    table_rows = []
                changed = {n: row[n] for n in columns if row[n] != previous[n]}
                if changed:
                    steps.append({"set": changed})
                steps.append({"tick": run})
            else:
                table_rows.extend([[r[n] for n in columns] for r in self.rows[index:index + run]])
            previous = {n: row[n] for n in columns}
            index += run
        if table_rows:
            steps.append({"table": {"columns": columns, "rows": table_rows}})
        steps.append({"expect_all": [{"signal": n, "value": v} for n, v in expect.items()]})
        return {"top": self.top, "description": description, "steps": steps}


def load_memories(bench: Bench, rb: list[int], sw: list[int]) -> dict:
    """ME_tb.v と同じ順序でリセットとメモリ書き込みを行い、各区切りの周期番号を返す。"""
    marks = {"reset_tick": bench.cycle}
    bench.set(in_rst=1, me_enable=0, in_sw_write_en=1, in_sw_write_addr=0, in_sw_write_data=0,
              in_rb_write_en=1, in_rb_write_addr=0, in_rb_write_data=0)
    bench.tick()
    bench.set(in_rst=0)
    marks["load_first_tick"] = bench.cycle
    for addr in range(SW_DEPTH):
        bench.set(in_sw_write_addr=addr, in_sw_write_data=sw[addr])
        if addr < RB_DEPTH:
            bench.set(in_rb_write_addr=addr, in_rb_write_data=rb[addr])
        elif addr == RB_DEPTH:
            # ME_tb.v はアドレスを +1 した後（8 ビットなので 0 に戻る）に書き込み許可を下ろす。
            bench.set(in_rb_write_en=0, in_rb_write_addr=0)
            marks["rb_load_end_tick"] = bench.cycle
        bench.tick()
    bench.set(in_sw_write_en=0, in_sw_write_addr=SW_DEPTH)
    marks["sw_load_end_tick"] = bench.cycle
    bench.tick(2)  # ME_tb.v: read_DONE の後 #(CLK*2) 待ってから me_enable を上げる
    return marks


def run_until_done(bench: Bench, limit: int = 6000) -> dict:
    """me_enable を上げ、out_DONE が 1 になったエッジまで進める。ME_tb.v の process_counter と同じ数を返す。"""
    bench.set(me_enable=1)
    start = bench.cycle
    while not bench.get("out_DONE"):
        if bench.cycle - start >= limit:
            return {"me_enable_tick": start, "done": False, "process_cycles": bench.cycle - start}
        bench.tick()
    bench.set(me_enable=0)  # ME_tb.v: wait(out_DONE) の直後に me_enable = 0
    return {"me_enable_tick": start, "done": True, "process_cycles": bench.cycle - start,
            "done_tick": bench.cycle, "out_min_SAD": bench.get("out_min_SAD")}
