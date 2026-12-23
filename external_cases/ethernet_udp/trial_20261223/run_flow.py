"""内容推定（classify）とブロック図（diagram）を CLI で実行し、結果を記録する。

使い方: python run_flow.py --round 1   （シム適用版 RTL）
        python run_flow.py --round 3   （元の RTL）
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from common import HERE, REPO, RESULTS, RTL_NAMES, WORK, design_paths, rel, write_json

DIAGRAM_TOPS = ["ethernet_top", "ethernet", "udp_send", "udp_receive", "crc"]


def cli(args: list[str]) -> dict:
    env = dict(os.environ, PYTHONPATH=str(REPO / "src"), PYTHONIOENCODING="utf-8")
    start = time.perf_counter()
    proc = subprocess.run([sys.executable, "-m", "rtlsim", *args], capture_output=True, text=True, encoding="utf-8",
                          env=env, cwd=REPO)
    shown = [rel(Path(a)) if (os.sep in a or "/" in a) and Path(a).is_absolute() else a for a in args]
    return {"command": "python -m rtlsim " + " ".join(shown), "returncode": proc.returncode,
            "stdout": proc.stdout, "stderr": proc.stderr.strip().splitlines()[-3:],
            "elapsed_s": round(time.perf_counter() - start, 2)}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--round", type=int, choices=(1, 3), required=True)
    args = parser.parse_args()
    figures = HERE / "figures" if args.round == 3 else WORK / "round1" / "figures"
    figures.mkdir(parents=True, exist_ok=True)
    record: dict = {"round": args.round, "classify": {}, "diagram": {}}

    for name in RTL_NAMES:
        path = design_paths(args.round, [name])[0]
        result = cli(["classify", str(path), "--json"])
        if result["returncode"] == 0:
            data = json.loads(result["stdout"])
            result["summary"] = {key: data.get(key) for key in ("module", "primary_type", "scores", "mixed",
                                                                 "recommended_scenario", "evidence", "unknowns")}
        else:
            result["summary"] = None
        result.pop("stdout")
        record["classify"][name] = result

    all_paths = design_paths(args.round)
    for top in DIAGRAM_TOPS:
        svg = figures / f"{top}.svg"
        graph = WORK / f"round{args.round}" / "graphs" / f"{top}.graph.json"
        graph.parent.mkdir(parents=True, exist_ok=True)
        result = cli(["diagram", *[str(p) for p in all_paths], "--top", top, "--out", str(svg),
                      "--graph-json", str(graph)])
        result["stdout"] = result["stdout"].strip().splitlines()
        if result["returncode"] == 0:
            data = json.loads(graph.read_text(encoding="utf-8"))
            result["blocks"] = [block.get("label", block.get("id")) for block in data["blocks"]]
            result["edges"] = len(data["edges"])
            result["svg"] = rel(svg)
        record["diagram"][top] = result

    write_json(RESULTS / f"round{args.round}" / "flow.json", record)
    for name, item in record["classify"].items():
        summary = item["summary"] or {}
        print("classify", name, item["returncode"], summary.get("primary_type"), item["stderr"][-1:] or "")
    for top, item in record["diagram"].items():
        print("diagram", top, item["returncode"], item["stdout"][:2], item.get("blocks"), item["stderr"][-1:] or "")
    return 0


if __name__ == "__main__":
    sys.exit(main())
