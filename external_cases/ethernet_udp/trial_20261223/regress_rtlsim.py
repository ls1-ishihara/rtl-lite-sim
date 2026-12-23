"""rtl_lite_sim 本体の改修（R2）が PicoRV32 の既存成果を壊していないかを確かめる回帰スクリプト。

tests/ の PicoRV32 系テストは third_party/ をリポジトリの親フォルダから探すため、third_party/ を
リポジトリ直下に置いたこの環境では何もせずに成功扱いになる（H10）。ここではテストファイルを書き換えずに、
読み込んだテストモジュールのパス定数をリポジトリ直下の third_party/picorv32 に差し替えて全テスト関数を実行する。
あわせて、block_diagram_trial_20261209 のブロック図 3 枚を CLI で再生成し、保存済みの SVG とバイト単位で比べる。

使い方（試行フォルダから）:
    ..\\..\\..\\.venv\\Scripts\\python.exe regress_rtlsim.py --label r2
    ..\\..\\..\\.venv\\Scripts\\python.exe regress_rtlsim.py --label head --src work\\head\\src --tests work\\head\\tests
（work\\head は `git archive HEAD src tests` を展開したもの）
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import subprocess
import sys
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
PICO = REPO / "third_party" / "picorv32"
DIAGRAM_CASE = REPO / "external_cases" / "picorv32" / "block_diagram_trial_20261209"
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
# テストモジュールごとの差し替え。third_party の場所を決める定数と、--tests で別の場所のテストを使うときの
# 入力フォルダ（examples/、external_cases/picorv32/）をリポジトリの実体へ向ける。
FAKE_ROOT = REPO / "_fake_root_for_parent_lookup"
PATCHES = {
    "test_classify": {"PICO_PATH": PICO / "picorv32.v", "EXAMPLE_DIR": REPO / "examples"},
    # ROOT_DIR.parent / "third_party" を REPO 直下へ向ける
    "test_picorv32_regs_case": {"ROOT_DIR": FAKE_ROOT, "CASE_DIR": REPO / "external_cases" / "picorv32"},
    "test_verilog_always_comb": {"__file__": str(FAKE_ROOT / "tests" / "test_verilog_always_comb.py")},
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
    parser.add_argument("--tests", default=str(REPO / "tests"), help="使うテストのフォルダ")
    args = parser.parse_args()
    src = Path(args.src).resolve()
    missing = [str(PICO / f) for f in PICOSOC_FILES if not (PICO / f).exists()]
    if missing:
        print("PicoRV32 のファイルがありません: " + ", ".join(missing), file=sys.stderr)
        return 2
    sys.path.insert(0, str(src))
    import rtlsim  # テストモジュールより先に読み込み、指定した src の rtlsim を使わせる

    print(f"rtlsim: {Path(rtlsim.__file__).parent}", flush=True)
    tests = run_tests(Path(args.tests).resolve())
    diagrams = run_diagrams(src, HERE / "work" / "regress" / args.label)
    summary = {
        "label": args.label,
        "rtlsim": str(Path(rtlsim.__file__).parent.relative_to(REPO)),
        "tests_passed": sum(t["status"] == "passed" for t in tests),
        "tests_total": len(tests),
        "diagrams_identical": sum(d["identical_to_figure"] for d in diagrams.values()),
        "diagrams_total": len(diagrams),
        "tests": tests,
        "diagrams": diagrams,
    }
    path = HERE / "results" / "round2" / f"regress_{args.label}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(summary, ensure_ascii=False, indent=2)
    for form in (str(REPO), REPO.as_posix()):  # ユーザー名を含むローカルパスを記録に残さない
        text = text.replace(json.dumps(form, ensure_ascii=False)[1:-1], "<repo>")
    path.write_text(text + "\n", encoding="utf-8")
    print(f"tests {summary['tests_passed']}/{summary['tests_total']}, "
          f"diagrams {summary['diagrams_identical']}/{summary['diagrams_total']} -> {path.relative_to(HERE)}")
    return 0 if summary["tests_passed"] == summary["tests_total"] else 1


if __name__ == "__main__":
    sys.exit(main())
