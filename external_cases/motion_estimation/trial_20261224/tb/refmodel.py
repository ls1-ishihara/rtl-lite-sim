"""Python の参照モデル。テストケースの読み込みと、全探索 SAD の計算を行う。

座標の約束（元リポジトリの min_SAD.py と同じ）:
- 参照ブロック RB は 16×16、アドレス = r*16 + c（行優先）。
- 探索窓 SW は 31×31、アドレス = row*31 + col（行優先）。
- 候補位置 (dy, dx) の SAD = Σ |RB[r][c] - SW[r+dy][c+dx]|（dy, dx = 0..15）。
"""
from __future__ import annotations

import random
from pathlib import Path

RB_N = 16
SW_N = 31
SHIFTS = SW_N - RB_N + 1  # 16 通り


def read_binary_lines(path: Path) -> list[int]:
    return [int(line.strip(), 2) for line in path.read_text(encoding="ascii").splitlines() if line.strip()]


def read_decimal_lines(path: Path) -> list[int]:
    return [int(line.strip()) for line in path.read_text(encoding="ascii").splitlines() if line.strip()]


def load_repo_testcase(testcase_dir: Path) -> dict:
    """元リポジトリ testbench/testcase/ の *_hw.txt（2 進）を読み、*_sw.txt（10 進）と突き合わせる。"""
    rb = read_binary_lines(testcase_dir / "ReferenceBlock_hw.txt")
    sw = read_binary_lines(testcase_dir / "SearchWindowMemory_hw.txt")
    rb_dec = read_decimal_lines(testcase_dir / "ReferenceBlock_sw.txt")
    sw_dec = read_decimal_lines(testcase_dir / "SearchWindowMemory_sw.txt")
    expected = int((testcase_dir / "min_SAD.txt").read_text(encoding="ascii").strip(), 16)
    return {"rb": rb, "sw": sw, "hw_sw_files_agree": rb == rb_dec and sw == sw_dec, "min_sad_txt": expected}


def sad_table(rb: list[int], sw: list[int]) -> list[list[int]]:
    table = []
    for dy in range(SHIFTS):
        row = []
        for dx in range(SHIFTS):
            total = 0
            for r in range(RB_N):
                base = (r + dy) * SW_N + dx
                for c in range(RB_N):
                    total += abs(rb[r * RB_N + c] - sw[base + c])
            row.append(total)
        table.append(row)
    return table


def best(table: list[list[int]]) -> dict:
    value = min(min(row) for row in table)
    positions = [[dy, dx] for dy in range(SHIFTS) for dx in range(SHIFTS) if table[dy][dx] == value]
    return {"min_sad": value, "positions": positions}


def random_case(seed: int) -> dict:
    rng = random.Random(seed)
    return {"rb": [rng.randrange(256) for _ in range(RB_N * RB_N)],
            "sw": [rng.randrange(256) for _ in range(SW_N * SW_N)]}


def planted_case(seed: int, dy: int, dx: int, noise: int) -> dict:
    """乱数の探索窓に、参照ブロックを (dy, dx) へ ±noise の誤差で埋め込む（最小位置が既知になる）。"""
    rng = random.Random(seed)
    sw = [rng.randrange(256) for _ in range(SW_N * SW_N)]
    rb = [rng.randrange(256) for _ in range(RB_N * RB_N)]
    for r in range(RB_N):
        for c in range(RB_N):
            value = rb[r * RB_N + c] + rng.randint(-noise, noise)
            sw[(r + dy) * SW_N + (c + dx)] = min(255, max(0, value))
    return {"rb": rb, "sw": sw}


def constant_case(rb_value: int, sw_value: int) -> dict:
    """全画素が同じ値（SAD がすべて等しい、同値時の動作と最大値の確認用）。"""
    return {"rb": [rb_value] * (RB_N * RB_N), "sw": [sw_value] * (SW_N * SW_N)}
