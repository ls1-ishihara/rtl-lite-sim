"""R1（シムを当てた RTL）と R3（元の RTL）の波形全体が同じかを確かめる。

R1 の記録にある waveform_sha256 は export_waveform_json() の文字列の SHA-256 である。各周期の変化の辞書は、
信号名の並びが PYTHONHASHSEED（プロセスごとの文字列ハッシュの種）で変わるため、別のプロセスで計算すると
値の中身が同じでも SHA-256 が変わる。そこで次の 3 点を記録する。

1. 同じプロセスでリポジトリのテストケースを両方の RTL で動かし（DONE 後 600 周期の保持まで）、
   waveform() と pre_edge_waveform() の中身が等しいか。
2. 信号名の順に並べた正規形の SHA-256（両方の RTL で同じになるはず）。
3. 種を 0, 1, 2 にした子プロセスで、生の SHA-256 は種によって変わり、正規形は変わらないこと。

使い方: python waveform_equivalence.py   （結果は results/round3/waveform_equivalence.json）
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys

from common import HERE, ME_DIR, RESULTS, design_paths, read_design, write_json

sys.path.insert(0, str(HERE / "tb"))
from refmodel import load_repo_testcase  # noqa: E402
from tbkit import Bench  # noqa: E402

import run_tb  # noqa: E402

SEED_TICKS = 20


def raw_sha256(bench: Bench) -> str:
    return hashlib.sha256(bench.sim.export_waveform_json().encode()).hexdigest()


def child() -> None:
    """種の違いを見るための短い実行。リセットのあと数周期だけ動かして 2 種類の SHA-256 を出す。"""
    bench = Bench(read_design(design_paths(3)))
    bench.set(in_rst=1)
    bench.tick()
    bench.set(in_rst=0)
    bench.tick(SEED_TICKS)
    changes = list(bench.sim.waveform()[0]["changes"])
    print(json.dumps({"raw": raw_sha256(bench), "canonical": run_tb.canonical_waveform_sha256(bench),
                      "first_register_keys": changes[len(bench.input_names):len(bench.input_names) + 3]}))


def main() -> None:
    repo = load_repo_testcase(ME_DIR / "testbench" / "testcase")
    data = {"rb": repo["rb"], "sw": repo["sw"]}
    benches = {}
    for round_no in (1, 3):
        case, bench = run_tb.run_case(read_design(design_paths(round_no)), "repo_testcase", data, hold=True)
        benches[round_no] = (case, bench)
        print(f"round{round_no}: out={case['out_min_SAD']} done={case['done_tick']} ticks={bench.cycle}", flush=True)
    (_, b1), (_, b3) = benches[1], benches[3]
    record = {
        "ticks": [b1.cycle, b3.cycle],
        "waveform_equal": b1.sim.waveform() == b3.sim.waveform(),
        "pre_edge_waveform_equal": b1.sim.pre_edge_waveform() == b3.sim.pre_edge_waveform(),
        "signal_info_equal": b1.sim.signal_info() == b3.sim.signal_info(),
        "signal_count": len(b3.sim.signal_info()),
        "canonical_sha256": {"round1_shim": run_tb.canonical_waveform_sha256(b1),
                             "round3_original": run_tb.canonical_waveform_sha256(b3)},
        "raw_sha256_same_process": {"round1_shim": raw_sha256(b1), "round3_original": raw_sha256(b3)},
    }
    seeds = []
    for seed in (0, 0, 1, 2):
        env = dict(os.environ, PYTHONHASHSEED=str(seed))
        out = subprocess.run([sys.executable, __file__, "--child"], env=env, cwd=HERE, capture_output=True,
                             text=True, check=True)
        seeds.append({"PYTHONHASHSEED": seed, **json.loads(out.stdout.strip().splitlines()[-1])})
    record["seed_demo"] = {"ticks_after_reset": SEED_TICKS, "runs": seeds,
                           "raw_values": len({item["raw"] for item in seeds}),
                           "canonical_values": len({item["canonical"] for item in seeds})}
    write_json(RESULTS / "round3" / "waveform_equivalence.json", record)
    print(json.dumps({k: v for k, v in record.items() if k != "seed_demo"}, indent=1))
    print(json.dumps(record["seed_demo"], indent=1))


if __name__ == "__main__":
    child() if "--child" in sys.argv else main()
