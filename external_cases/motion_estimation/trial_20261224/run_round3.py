"""R3: 本体修正後の rtl_lite_sim CLI を、無修正の元 RTL にそのまま当てる。

1. classify を 8 ファイルに当てる（R1 では 7/8 が構文エラー）。
2. diagram で MotionEstimationTop・Datapath・ControlUnit のブロック図を figures/ に書く。
3. run で run_tb.py 3 が書いたシナリオ（元リポジトリの testcase）を再生し、期待値の照合と
   トップポートのタイミングチャート（WaveJSON と SVG）の出力を確かめる。

前提: 先に `python run_tb.py 3` を実行して scenarios/me_repo_testcase.json と results/round3/tb_results.json を作っておく。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time

from common import HERE, REPO, RESULTS, WORK, rel, rtl_paths, write_json

PY = sys.executable
OUT = RESULTS / "round3"
DIAGRAM_TOPS = ["MotionEstimationTop", "Datapath", "ControlUnit"]


def cli(*args: str) -> dict:
    started = time.perf_counter()
    proc = subprocess.run(
        [PY, "-m", "rtlsim", *args], cwd=REPO, capture_output=True, text=True,
        encoding="utf-8", errors="replace", env={**os.environ, "PYTHONPATH": "src", "PYTHONIOENCODING": "utf-8"},
    )
    lines = [line for line in (proc.stdout + proc.stderr).splitlines() if line.strip()]
    return {"command": "python -m rtlsim " + " ".join(args), "exit": proc.returncode, "tail": lines[-4:],
            "seconds": round(time.perf_counter() - started, 1), "_stdout": proc.stdout}


def main() -> None:
    sys.stdout.reconfigure(errors="replace")
    files = [rel(p) for p in rtl_paths()]
    record: dict = {"classify": [], "diagram": [], "run": None}

    for path in files:
        item = cli("classify", path, "--json")
        stdout = item.pop("_stdout")
        if item["exit"] == 0:
            data = json.loads(stdout)
            item["tail"] = []
            item["summary"] = {k: data.get(k) for k in ("status", "top", "primary_type", "mixed", "scores")}
            item["summary"]["evidence"] = data.get("evidence", [])[:4]
        record["classify"].append(item)

    (HERE / "figures").mkdir(exist_ok=True)
    for top in DIAGRAM_TOPS:
        svg = HERE / "figures" / f"{top}.svg"
        graph = WORK / "graph" / f"{top}.json"
        graph.parent.mkdir(parents=True, exist_ok=True)
        item = cli("diagram", *files, "--top", top, "--out", rel(svg), "--graph-json", rel(graph))
        item.pop("_stdout")
        if item["exit"] == 0:
            data = json.loads(graph.read_text(encoding="utf-8"))
            item["graph"] = {k: len(v) for k, v in data.items() if isinstance(v, list)}
            item["svg_bytes"] = svg.stat().st_size
        record["diagram"].append(item)

    tb = json.loads((OUT / "tb_results.json").read_text(encoding="utf-8"))
    done = tb["cases"][0]["done_tick"]
    scenario = rel(HERE / "scenarios" / "me_repo_testcase.json")
    wave = HERE / "wavejson" / "cli_top_ports_done.json"
    svg = HERE / "timing" / "cli_top_ports_done.svg"
    item = cli("run", *files, scenario, "--top", "MotionEstimationTop",
               "--wavejson", rel(wave), "--wavejson-start", str(done - 6), "--wavejson-end", str(done + 3),
               "--wavesvg", rel(svg), "--vcd", rel(WORK / "me_repo_testcase.vcd"))
    item.pop("_stdout")
    item["window"] = [done - 6, done + 3]
    item["wavejson_lanes"] = [lane.get("name") for lane in json.loads(wave.read_text(encoding="utf-8"))["signal"]] \
        if wave.exists() else None
    record["run"] = item

    write_json(OUT / "flow.json", record)
    for item in record["classify"]:
        print(f"[exit={item['exit']}] {item['command'][-60:]} -> {item.get('summary', {}).get('primary_type')} "
              f"{item['seconds']}s {item['tail'][-1:] if item['exit'] else ''}")
    for item in record["diagram"]:
        print(f"[exit={item['exit']}] diagram {item['command'].split('--top ')[1].split()[0]} "
              f"graph={item.get('graph')} {item['seconds']}s {item['tail'][-1:]}")
    print(f"[exit={record['run']['exit']}] run {record['run']['seconds']}s lanes={record['run']['wavejson_lanes']}")
    for line in record["run"]["tail"]:
        print("   " + line[:200])


if __name__ == "__main__":
    main()
