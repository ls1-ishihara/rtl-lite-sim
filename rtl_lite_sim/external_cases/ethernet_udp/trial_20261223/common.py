"""試行スクリプト共通の設定（パス解決と rtlsim の読み込み）。"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
THIRD_PARTY = REPO.parent / "third_party"
PICO_CASE = Path(os.environ.get("PICO_CASE_DIR", REPO.parent / "external_cases" / "picorv32")).resolve()
SRC = REPO / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

# 外部 RTL は rtl_lite_sim と同じ階層の third_party/ に置く。
RTL_DIR = Path(os.environ.get("ETH_RTL_DIR", THIRD_PARTY / "Ethernet-design-verilog")).resolve()
# v1.2（ルート直下）の 5 ファイル。hdl/ は v1.0 の旧版なので使わない。
RTL_NAMES = ["crc.v", "udp_send.v", "udp_receive.v", "ethernet.v", "ethernet_top.v"]
STUB_IO_BUF = HERE / "stubs" / "io_buf.v"
WORK = HERE / "work"
RESULTS = HERE / "results"


def rtl_paths(names: list[str] | None = None) -> list[Path]:
    return [RTL_DIR / name for name in (names or RTL_NAMES)]


def design_paths(round_no: int, names: list[str] | None = None) -> list[Path]:
    """R1 はシム適用版（work/shim）、R3 は元の RTL を使う。ethernet.v を含むときは io_buf スタブを足す。"""
    names = names or RTL_NAMES
    base = WORK / "shim" if round_no == 1 else RTL_DIR
    paths = [base / name for name in names]
    if "ethernet.v" in names:
        paths.append(STUB_IO_BUF)
    return paths


def read_design(paths: list[Path]) -> str:
    """CLI（rtlsim run / diagram）と同じ規則でファイルを読み、連結する。"""
    try:
        from rtlsim.source_io import read_rtl_text  # R2 で追加する読み込み関数
    except ImportError:  # R1 時点の rtlsim には無い（UTF-8 固定）
        def read_rtl_text(path):
            return Path(path).read_text(encoding="utf-8")
    return "\n".join(read_rtl_text(path) for path in paths)


def redact_repo(text: str) -> str:
    """JSON 文字列中のローカルの絶対パスを置き換える。"""
    paths = ((RTL_DIR, "<ethernet-rtl>"), (PICO_CASE, "<pico-case>"),
             (THIRD_PARTY, "<third-party>"), (REPO, "<repo>"))
    for path, label in paths:
        for form in (str(path), path.as_posix()):
            text = text.replace(json.dumps(form, ensure_ascii=False)[1:-1], label)
    return text


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(redact_repo(json.dumps(data, ensure_ascii=False, indent=2)) + "\n", encoding="utf-8")


def rel(path: Path) -> str:
    """記録用に、リポジトリルートからの相対パス（'/' 区切り）を返す。"""
    try:
        return Path(os.path.relpath(path.resolve(), REPO)).as_posix()
    except ValueError:  # Windows ではドライブが異なると相対パスを作れない。
        return path.resolve().as_posix()
