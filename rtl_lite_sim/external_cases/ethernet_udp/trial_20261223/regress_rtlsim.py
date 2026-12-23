"""rtl_lite_sim 本体の改修（R2）が PicoRV32 の既存成果を壊していないかを確かめる回帰スクリプト。

元のワークスペースで使ったテストと図を基準にする。読み込んだテストの入力先をそろえ、ブロック図 3 枚も
保存済みの SVG とバイト単位で比べる。試行の基準は既定では親の external_cases/picorv32 を使う。
別の場所に置いた場合は PICO_CASE_DIR と --tests で指定する。

使い方（試行フォルダから）:
    ..\\..\\..\\.venv\\Scripts\\python.exe regress_rtlsim.py --label r2
    ..\\..\\..\\.venv\\Scripts\\python.exe regress_rtlsim.py --label head --src work\\head\\src --tests work\\head\\tests
（work\\head は元のリポジトリの `git archive 080abfb src tests` を展開したもの）
"""
from __future__ import annotations

import argparse
import importlib.util
import os
import subprocess
import sys
import time
import traceback
from pathlib import Path

from common import HERE, PICO_CASE, REPO, THIRD_PARTY, rel, write_json

PICO = THIRD_PARTY / "picorv32"
DIAGRAM_CASE = PICO_CASE / "block_diagram_trial_20261209"
PICOSOC_FILES = ["picosoc/picosoc.v", "picorv32.v", "picosoc/spimemio.v", "picosoc/simpleuart.v"]
PICOSOC_PARAMS = [
    "STACKADDR=1024", "PROGADDR_RESET=1048576", "PROGADDR_IRQ=0", "BARREL_SHIFTER=1", "COMPRESSED_ISA=1",
    "ENABLE_COUNTERS=1", "ENABLE_MUL=1", "ENABLE_DIV=1", "ENABLE_FAST_MUL=0", "ENABLE_IRQ=1", "ENABLE_IRQ_QREGS=0",
]
DIAGRAMS = {
    "picosoc_level1": (PICOSOC_FILES, ["--top", "picosoc"]),
    "picorv32_core_picosoc_cfg": (PICOSOC_FILES, ["--top", "picorv32"] + [f"--param={p}" for p in PICOSOC_PARAMS]),
    "picorv32_core_default": (["picorv32.v"], ["--top", "picorv32"]),
}
# 読み込むテストの版にかかわらず、同じ RTL と試行データを使う。
PATCHES = {
    "test_classify": {"PICO_PATH": PICO / "picorv32.v", "EXAMPLE_DIR": REPO / "examples"},
    "test_picorv32_regs_case": {"ROOT_DIR": REPO, "CASE_DIR": PICO_CASE},
    "test_verilog_always_comb": {"__file__": str(REPO / "tests" / "test_verilog_always_comb.py")},
    "test_verilog_grammar_ext": {"PICORV32_DIR": PICO},
}


def run_tests(tests_dir: Path) -> list[dict]:
    results = []
    for module_name, patch in PATCHES.items():
        spec = importlib.util.spec_from_file_location(module_name, tests_dir / f"{module_name}.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        for key, value in patch.items():
            setattr(module, key, value)
        for name, func in vars(module).items():
            if not (name.startswith("test_") and callable(func)):
                continue
            start = time.perf_counter()
            try:
                func()
                status, detail = "passed", ""
            except Exception as exc:  # 失敗内容を記録して次へ進む
                status, detail = "failed", "".join(traceback.format_exception_only(type(exc), exc)).strip()
            results.append({
                "test": f"{module_name}.{name}",
                "status": status,
                "seconds": round(time.perf_counter() - start, 2),
                "detail": detail[:600],
            })
            print(f"[{status}] {module_name}.{name} ({results[-1]['seconds']}s)", flush=True)
    return results


def run_diagrams(src: Path, out_dir: Path) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, PYTHONPATH=str(src), PYTHONIOENCODING="utf-8")
    report = {}
    for name, (files, extra) in DIAGRAMS.items():
        out = out_dir / f"{name}.svg"
        cmd = [sys.executable, "-m", "rtlsim", "diagram", *[str(PICO / f) for f in files], *extra,
               "--config", str(DIAGRAM_CASE / "results" / "cli" / f"{name}.json"), "--out", str(out)]
        start = time.perf_counter()
        proc = subprocess.run(cmd, cwd=str(REPO), env=env, capture_output=True, encoding="utf-8")
        expected = DIAGRAM_CASE / "figures" / f"{name}.svg"
        report[name] = {
            "returncode": proc.returncode,
            "seconds": round(time.perf_counter() - start, 2),
            "identical_to_figure": out.exists() and out.read_bytes() == expected.read_bytes(),
            "stdout": proc.stdout.splitlines(),
            "stderr": proc.stderr.strip()[-600:],
        }
        print(f"[diagram] {name}: rc={proc.returncode} identical={report[name]['identical_to_figure']}", flush=True)
    return report


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--label", required=True, help="結果ファイル名に付ける名前（例: r2, head）")
    parser.add_argument("--src", default=str(REPO / "src"), help="使う rtlsim の src フォルダ")
    parser.add_argument("--tests", default=str(REPO.parent / "tests"), help="元のワークスペースのテストフォルダ")
    args = parser.parse_args()
    src = Path(args.src).resolve()
    tests_dir = Path(args.tests).resolve()
    missing = [str(PICO / f) for f in PICOSOC_FILES if not (PICO / f).exists()]
    if missing:
        print("PicoRV32 のファイルがありません: " + ", ".join(missing), file=sys.stderr)
        return 2
    missing = [tests_dir / f"{name}.py" for name in PATCHES if not (tests_dir / f"{name}.py").is_file()]
    if not DIAGRAM_CASE.is_dir():
        missing.append(DIAGRAM_CASE)
    if missing:
        print("回帰の基準がありません: " + ", ".join(map(str, missing)), file=sys.stderr)
        return 2
    sys.path.insert(0, str(src))
    import rtlsim  # テストモジュールより先に読み込み、指定した src の rtlsim を使わせる

    print(f"rtlsim: {Path(rtlsim.__file__).parent}", flush=True)
    tests = run_tests(tests_dir)
    diagrams = run_diagrams(src, HERE / "work" / "regress" / args.label)
    summary = {
        "label": args.label,
        "rtlsim": rel(Path(rtlsim.__file__).parent),
        "tests_passed": sum(t["status"] == "passed" for t in tests),
        "tests_total": len(tests),
        "diagrams_identical": sum(d["identical_to_figure"] for d in diagrams.values()),
        "diagrams_total": len(diagrams),
        "tests": tests,
        "diagrams": diagrams,
    }
    path = HERE / "results" / "round2" / f"regress_{args.label}.json"
    write_json(path, summary)
    print(f"tests {summary['tests_passed']}/{summary['tests_total']}, "
          f"diagrams {summary['diagrams_identical']}/{summary['diagrams_total']} -> {path.relative_to(HERE)}")
    return 0 if all(t["status"] == "passed" for t in tests) and all(
        diagram["returncode"] == 0 and diagram["identical_to_figure"] for diagram in diagrams.values()
    ) else 1


if __name__ == "__main__":
    sys.exit(main())
