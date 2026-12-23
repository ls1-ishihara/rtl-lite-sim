"""R1: 現行 rtl_lite_sim を無修正の RTL に当て、止まる箇所を 1 件ずつ切り分ける。

1. CLI（classify / diagram / run）を素の RTL にそのまま当てて、利用者が見る結果を記録する。
2. ファイルごとに parse を繰り返し、エラー行に効くシム変換だけを当てて次のエラーを記録する。
3. パースが通った後、エラボレーション（Simulator.load）の問題を記録する。
4. 全変換を当てたシム済み RTL を work/shim/ に書き出す（R1 の後続作業で使う）。
"""
from __future__ import annotations

import os
import subprocess
import sys

from common import HERE, REPO, RESULTS, RTL_NAMES, SRC, STUB_IO_BUF, WORK, rel, rtl_paths, write_json

sys.path[:0] = [str(HERE / "shim"), str(SRC)]
from make_shim import BY_NAME, TRANSFORMS, apply_all, decode_source  # noqa: E402

from rtlsim import Simulator  # noqa: E402
from rtlsim.parser import parse_source  # noqa: E402

PY = sys.executable
OUT = RESULTS / "round1"


def cli(*args: str) -> dict:
    proc = subprocess.run(
        [PY, "-m", "rtlsim", *args], cwd=REPO, capture_output=True, text=True,
        encoding="utf-8", errors="replace", env={**os.environ, "PYTHONPATH": "src"},
    )
    lines = [line for line in (proc.stdout + proc.stderr).splitlines() if line.strip()]
    return {"command": "python -m rtlsim " + " ".join(args), "exit": proc.returncode, "tail": lines[-4:]}


def asis_cli() -> list[dict]:
    files = [rel(p) for p in rtl_paths()]
    results = []
    for path in files:
        results.append(cli("classify", path, "--json"))
    stub = rel(STUB_IO_BUF)
    results.append(cli("diagram", *files, stub, "--top", "ethernet", "--out", rel(WORK / "asis_ethernet.svg")))
    smoke = rel(HERE / "scenarios" / "smoke_reset.json")
    results.append(cli("run", *files, stub, smoke, "--top", "ethernet"))
    return results


def _error_line(exc: Exception) -> int | None:
    line = getattr(exc, "line", None)
    if isinstance(line, int) and line > 0:
        return line
    return None


def isolate_file(name: str) -> tuple[str, list[dict]]:
    """1 ファイルについて、エラー → そのエラー行に効く変換、を繰り返す。"""
    data = (rtl_paths([name])[0]).read_bytes()
    steps: list[dict] = []
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        line = data.count(b"\n", 0, exc.start) + 1
        steps.append({"stage": "read", "issue": "H7", "error": f"UnicodeDecodeError: {exc.reason} (byte {exc.start}, line {line})",
                      "fix": "decode_gb18030"})
        text, _ = decode_source(data)
    remaining = list(TRANSFORMS)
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
                new_text, changed = transform.apply(text)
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
    stub = STUB_IO_BUF.read_text(encoding="utf-8")
    results = []
    for top, with_stub in (("ethernet", False), ("ethernet", True), ("ethernet_top", True),
                           ("udp_send", False), ("udp_receive", False), ("crc", False)):
        sim = Simulator()
        try:
            sim.load(joined + ("\n" + stub if with_stub else ""), top=top)
            info = sim.signal_info()
            results.append({"top": top, "io_buf_stub": with_stub, "result": "ok", "signals": len(info)})
        except Exception as exc:  # noqa: BLE001
            results.append({"top": top, "io_buf_stub": with_stub, "result": "error",
                            "error": f"{type(exc).__name__}: {str(exc).strip().splitlines()[0]}"})
    return results


def main() -> None:
    record: dict = {"asis_cli": asis_cli(), "isolation": {}, "elaboration_after_shim": None, "shim_applied": {}}
    shimmed: dict[str, str] = {}
    for name in RTL_NAMES:
        text, steps = isolate_file(name)
        record["isolation"][name] = steps
        full_text, applied = apply_all(decode_source(rtl_paths([name])[0].read_bytes())[0])
        shimmed[name] = full_text
        record["shim_applied"][name] = applied
        if text != full_text:
            record["isolation"][name].append({"note": "切り分けで当てた変換と全変換の結果が異なる"})
    (WORK / "shim").mkdir(parents=True, exist_ok=True)
    for name, text in shimmed.items():
        (WORK / "shim" / name).write_text(text, encoding="utf-8", newline="")
    record["elaboration_after_shim"] = elaboration_checks(shimmed)
    record["transforms"] = {t.name: {"issue": t.issue, "note": t.note} for t in TRANSFORMS}
    write_json(OUT / "asis_and_isolation.json", record)
    for item in record["asis_cli"]:
        print(f"[exit={item['exit']}] {item['command'][:90]}\n    {item['tail'][-1][:160]}")
    for name, steps in record["isolation"].items():
        print(f"== {name}")
        for step in steps:
            print(f"   {step}")
    for item in record["elaboration_after_shim"]:
        print(f"load top={item['top']} stub={item['io_buf_stub']}: {item['result']} {item.get('error', '')}")


if __name__ == "__main__":
    main()
