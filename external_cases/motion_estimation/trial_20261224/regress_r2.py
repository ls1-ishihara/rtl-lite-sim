"""R2 の本体改修（位置指定接続・$clog2・parameter 省略）が既存の作図結果を変えていないかを確かめる。

保存済みのブロック図 SVG と、改修後の `rtlsim diagram` の出力をバイト単位で比べる。
  - PicoRV32: external_cases/picorv32/block_diagram_trial_20261209/figures の 3 枚（同じ作図設定 JSON を使う）
  - Ethernet UDP: external_cases/ethernet_udp/trial_20261223/figures の 5 枚（元の RTL から作図したもの）
使い方（試行フォルダから）: ..\\..\\..\\.venv\\Scripts\\python.exe regress_r2.py
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

from common import REPO, RESULTS, THIRD_PARTY, WORK, rel, write_json

PICO = THIRD_PARTY / "picorv32"
PICO_CASE = REPO / "external_cases" / "picorv32" / "block_diagram_trial_20261209"
PICOSOC_FILES = ["picosoc/picosoc.v", "picorv32.v", "picosoc/spimemio.v", "picosoc/simpleuart.v"]
PICOSOC_PARAMS = [
    "STACKADDR=1024", "PROGADDR_RESET=1048576", "PROGADDR_IRQ=0", "BARREL_SHIFTER=1", "COMPRESSED_ISA=1",
    "ENABLE_COUNTERS=1", "ENABLE_MUL=1", "ENABLE_DIV=1", "ENABLE_FAST_MUL=0", "ENABLE_IRQ=1", "ENABLE_IRQ_QREGS=0",
]
ETH = THIRD_PARTY / "Ethernet-design-verilog"
ETH_CASE = REPO / "external_cases" / "ethernet_udp" / "trial_20261223"
ETH_FILES = ["crc.v", "udp_send.v", "udp_receive.v", "ethernet.v", "ethernet_top.v"]


def cases() -> dict[str, tuple[list[str], Path]]:
    pico = [str(PICO / f) for f in PICOSOC_FILES]
    found = {
        "picosoc_level1": (pico + ["--top", "picosoc"], PICO_CASE),
        "picorv32_core_picosoc_cfg": (pico + ["--top", "picorv32"] + [f"--param={p}" for p in PICOSOC_PARAMS], PICO_CASE),
        "picorv32_core_default": ([str(PICO / "picorv32.v"), "--top", "picorv32"], PICO_CASE),
    }
    for top in ("ethernet_top", "ethernet", "udp_send", "udp_receive", "crc"):
        # Ethernet 試行と同じく、ベンダー固有セル io_buf は試行の stub で補う
        found[top] = ([str(ETH / f) for f in ETH_FILES] + [str(ETH_CASE / "stubs" / "io_buf.v"), "--top", top], ETH_CASE)
    return found


def main() -> int:
    out_dir = WORK / "regress"
    out_dir.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, PYTHONPATH=str(REPO / "src"), PYTHONIOENCODING="utf-8")
    report = {}
    for name, (args, case) in cases().items():
        out = out_dir / f"{name}.svg"
        expected = case / "figures" / f"{name}.svg"
        command = [sys.executable, "-m", "rtlsim", "diagram", *args, "--out", str(out)]
        if case == PICO_CASE:
            command += ["--config", str(case / "results" / "cli" / f"{name}.json")]
        if out.exists():
            out.unlink()
        start = time.perf_counter()
        proc = subprocess.run(command, cwd=str(REPO), env=env, capture_output=True, encoding="utf-8")
        report[name] = {
            "expected": rel(expected),
            "returncode": proc.returncode,
            "seconds": round(time.perf_counter() - start, 2),
            "identical": out.exists() and expected.exists() and out.read_bytes() == expected.read_bytes(),
            "stderr": proc.stderr.strip()[-400:],
        }
        print(f"[diagram] {name}: rc={proc.returncode} identical={report[name]['identical']}", flush=True)
    summary = {"identical": sum(r["identical"] for r in report.values()), "total": len(report), "diagrams": report}
    write_json(RESULTS / "round2" / "regress_diagrams.json", summary)
    print(f"identical {summary['identical']}/{summary['total']}")
    return 0 if summary["identical"] == summary["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
