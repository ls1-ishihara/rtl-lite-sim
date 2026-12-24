"""R1: 現行 rtl_lite_sim を無修正の RTL に当て、止まる箇所を 1 件ずつ切り分ける。

1. CLI（classify / diagram / run）を元の RTL にそのまま当てて、利用者が見る結果を記録する。
2. ファイルごとに parse を繰り返し、エラー行に効くシム変換だけを当てて次のエラーを記録する。
3. パースが通った後、エラボレーション（Simulator.load）の結果をトップごとに記録する。
4. 全変換を当てたシム済み RTL を work/shim/ に書き出す（R1 の後続作業で使う）。
"""
from __future__ import annotations

import os
import subprocess
import sys

from common import HERE, REPO, RESULTS, RTL_NAMES, SRC, WORK, rel, rtl_paths, write_json

sys.path[:0] = [str(HERE / "shim"), str(SRC)]
from make_shim import apply_all, build_transforms, port_orders_of  # noqa: E402

from rtlsim import Simulator  # noqa: E402
from rtlsim.parser import parse_source  # noqa: E402

PY = sys.executable
OUT = RESULTS / "round1"
TOPS = ["MotionEstimationTop", "Datapath", "ControlUnit", "ProcessingElements", "InstantMinComp",
        "MinTrackerComp", "SearchWindowMemory", "ReferenceBlockMemory"]


def cli(*args: str) -> dict:
    proc = subprocess.run(
        [PY, "-m", "rtlsim", *args], cwd=REPO, capture_output=True, text=True,
        encoding="utf-8", errors="replace", env={**os.environ, "PYTHONPATH": "src", "PYTHONIOENCODING": "utf-8"},
    )
    lines = [line for line in (proc.stdout + proc.stderr).splitlines() if line.strip()]
    return {"command": "python -m rtlsim " + " ".join(args), "exit": proc.returncode, "tail": lines[-4:]}


def asis_cli() -> list[dict]:
    files = [rel(p) for p in rtl_paths()]
    results = [cli("classify", path, "--json") for path in files]
    results.append(cli("diagram", *files, "--top", "MotionEstimationTop", "--out", rel(WORK / "asis_top.svg")))
    smoke = rel(HERE / "scenarios" / "smoke_reset.json")
    results.append(cli("run", *files, smoke, "--top", "MotionEstimationTop"))
    return results


def _error_line(exc: Exception) -> int | None:
    line = getattr(exc, "line", None)
    return line if isinstance(line, int) and line > 0 else None


def isolate_file(name: str, transforms) -> tuple[str, list[dict]]:
    """1 ファイルについて、エラー → そのエラー行に効く変換、を繰り返す。"""
    text = rtl_paths([name])[0].read_text(encoding="utf-8")
    steps: list[dict] = []
    remaining = list(transforms)
    for _ in range(20):
        try:
            parse_source(text)
            steps.append({"stage": "parse", "result": "ok"})
            break
        except Exception as exc:  # noqa: BLE001 - 失敗内容そのものを記録する
            message = f"{type(exc).__name__}: {str(exc).strip().splitlines()[0]}"
            line = _error_line(exc)
            source_line = text.split("\n")[line - 1].strip() if line else None
            chosen = None
            for transform in remaining:
                _, changed = transform.apply(text)
                if line in changed:
                    chosen = transform
                    break
            steps.append({"stage": "parse", "issue": chosen.issue if chosen else None, "error": message,
                          "line": line, "source": source_line, "fix": chosen.name if chosen else None})
            if chosen is None:
                break
            text, _ = chosen.apply(text)
            remaining.remove(chosen)
    return text, steps


def elaboration_checks(texts: dict[str, str]) -> list[dict]:
    joined = "\n".join(texts[name] for name in RTL_NAMES)
    results = []
    for top in TOPS:
        sim = Simulator()
        try:
            sim.load(joined, top=top)
            info = sim.signal_info()
            kinds: dict[str, int] = {}
            for item in info.values():
                kinds[item["kind"]] = kinds.get(item["kind"], 0) + 1
            results.append({"top": top, "result": "ok", "signals": len(info), "kinds": kinds})
        except Exception as exc:  # noqa: BLE001
            results.append({"top": top, "result": "error",
                            "error": f"{type(exc).__name__}: {str(exc).strip().splitlines()[0]}"})
    return results


def main() -> None:
    sys.stdout.reconfigure(errors="replace")
    originals = {name: rtl_paths([name])[0].read_text(encoding="utf-8") for name in RTL_NAMES}
    transforms = build_transforms(port_orders_of(list(originals.values())))
    record: dict = {"asis_cli": asis_cli(), "isolation": {}, "shim_applied": {}}
    shimmed: dict[str, str] = {}
    for name in RTL_NAMES:
        text, steps = isolate_file(name, transforms)
        full_text, applied = apply_all(originals[name], transforms)
        shimmed[name] = full_text
        record["isolation"][name] = steps
        record["shim_applied"][name] = applied
        if text != full_text:
            steps.append({"note": "切り分けで当てた変換と全変換の結果が異なる"})
        if full_text.count("\n") != originals[name].count("\n"):
            steps.append({"note": "シムで行数が変わった"})
    (WORK / "shim").mkdir(parents=True, exist_ok=True)
    for name, text in shimmed.items():
        (WORK / "shim" / name).write_text(text, encoding="utf-8", newline="")
    record["elaboration_after_shim"] = elaboration_checks(shimmed)
    record["transforms"] = {t.name: {"issue": t.issue, "note": t.note} for t in transforms}
    write_json(OUT / "asis_and_isolation.json", record)
    for item in record["asis_cli"]:
        print(f"[exit={item['exit']}] {item['command'][:100]}\n    {(item['tail'] or [''])[-1][:160]}")
    for name, steps in record["isolation"].items():
        print(f"== {name}")
        for step in steps:
            print(f"   {step}")
    for item in record["elaboration_after_shim"]:
        print(f"load top={item['top']}: {item['result']} {item.get('error', item.get('kinds', ''))}")


if __name__ == "__main__":
    main()
