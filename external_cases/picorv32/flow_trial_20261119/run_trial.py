"""Reproduce the PicoRV32 classification -> testbench -> waveform experiment."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
from datetime import datetime
from html import escape

from rtlsim import (
    Simulator,
    classify_rtl,
    extract_events_for_classification,
    recommend_scenario_template,
    run_scenario,
    to_ascii_waveform,
    to_vcd,
)
from rtlsim.parser import parse_source
from wavedrom_support import ASSETS, chart_html, finish_document, rows_chart, validate_spec

OUT = Path(__file__).resolve().parent
PROJECT = OUT.parents[2]
ROOT = PROJECT.parent
RTL = ROOT / "third_party" / "picorv32" / "picorv32.v"
SIGNALS = [
    "resetn", "cpu_state", "reg_pc", "reg_next_pc", "mem_state",
    "mem_valid", "mem_ready", "mem_instr", "mem_addr", "mem_wstrb",
    "mem_wdata", "mem_rdata", "mem_xfer", "cpuregs_write", "cpuregs_wrdata",
    "latched_rd", "instr_addi", "instr_lw", "instr_sw", "instr_jal", "trap",
]


def save_json(name: str, data: object) -> None:
    (OUT / name).write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def scrub(value: object) -> object:
    """実行環境の絶対パスを記録に残さない(ROOT配下は <workspace> に置換)。"""
    if isinstance(value, str):
        return value.replace(str(ROOT), "<workspace>")
    if isinstance(value, (list, tuple)):
        return [scrub(item) for item in value]
    if isinstance(value, dict):
        return {key: scrub(item) for key, item in value.items()}
    return value


def stamp(stage: str, **details: object) -> None:
    entry = scrub({"time": datetime.now().astimezone().isoformat(), "stage": stage, **details})
    with (OUT / "execution.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(entry, ensure_ascii=False) + "\n")
    print(stage, json.dumps(details, ensure_ascii=True), flush=True)


def command(label: str, args: list[str], expected_exit: int = 0) -> str:
    result = subprocess.run(
        args, cwd=ROOT, capture_output=True, encoding="utf-8",
        env=dict(os.environ, PYTHONPATH=str(PROJECT / "src"), PYTHONIOENCODING="utf-8"),
        timeout=120, check=False,
    )
    (OUT / f"{label}.log").write_text(scrub(result.stdout + result.stderr), encoding="utf-8")
    stamp(label, command=args, exit_code=result.returncode)
    if result.returncode != expected_exit:
        raise RuntimeError(f"{label}: exit {result.returncode}, expected {expected_exit}")
    return result.stdout


def score(transactions: list[dict], memory: dict[int, int]) -> list[dict]:
    stores = [t for t in transactions if t["type"] == "store"]
    loads = [t for t in transactions if t["type"] == "load"]
    fetches = [t for t in transactions if t["type"] == "ifetch"]
    checks: list[dict] = []

    def check(name: str, passed: bool, actual: object, expected: object) -> None:
        checks.append({"name": name, "passed": passed, "actual": actual, "expected": expected})

    values = [t["wdata"] for t in stores]
    check("store_progress", len(stores) >= 4, len(stores), ">=4")
    check("store_values", values == list(range(len(stores))), values, list(range(len(stores))))
    check("store_address_and_mask",
          bool(stores) and all(t["addr"] == 1020 and t["wstrb"] == 15 for t in stores),
          [[t["addr"], t["wstrb"]] for t in stores], "[1020,15] for every store")
    check("load_progress", len(loads) >= 3, len(loads), ">=3")
    check("load_values",
          [t["rdata"] for t in loads] == list(range(len(loads)))
          and all(t["addr"] == 1020 for t in loads),
          [[t["addr"], t["rdata"]] for t in loads], "[1020,0], [1020,1], ...")
    check("initial_ifetch_sequence",
          [t["addr"] for t in fetches[:6]] == [0, 4, 8, 12, 16, 20],
          [t["addr"] for t in fetches[:6]], [0, 4, 8, 12, 16, 20])
    check("backward_jump", sum(t["addr"] == 8 for t in fetches) >= 3,
          sum(t["addr"] == 8 for t in fetches), ">=3 fetches of address 8")
    expected = values[-1] if values else None
    check("final_memory", expected is not None and memory[255] == expected,
          memory[255], expected)
    return checks


def timing_chart(rows: list[dict], start: int, end: int, chart_id: str) -> None:
    names = ["mem_valid", "mem_ready", "mem_xfer", "mem_instr", "mem_wstrb",
             "mem_addr", "mem_wdata", "mem_rdata", "cpu_state", "reg_pc",
             "cpuregs_write", "cpuregs_wrdata", "trap"]
    samples = {row["cycle"]: row for row in rows}
    rows_chart(
        chart_id, f"PicoRV32 {chart_id}", "PRE", samples, start, end, names,
        {"mem_valid", "mem_ready", "mem_xfer", "mem_instr", "cpuregs_write", "trap"},
        {row["cycle"] for row in rows if row["mem_xfer"]},
    )


def simulate(source: str, stimulus: dict, wait_cycles: int) -> dict:
    sim = Simulator()
    sim.load(source, top="picorv32")
    ports = {p.name: p.direction for p in sim.module.ports}
    inputs = {name: 0 for name, direction in ports.items() if direction == "input"}
    for name, value in inputs.items():
        sim.set(name, value)
    sim.tick(stimulus["reset_cycles"])
    reset_check = sim.expect("trap", 0)
    sim.set("resetn", 1)
    memory = {int(k): int(v, 16) for k, v in stimulus["words"].items()}
    transactions: list[dict] = []
    samples: list[dict] = []
    replay_rows: list[list[int]] = []
    held: tuple[int, ...] | None = None
    countdown: int | None = None
    errors: list[str] = []
    trap_cycles: list[int] = []
    payload_names = ("mem_addr", "mem_wdata", "mem_wstrb", "mem_instr")
    for offset in range(stimulus["run_cycles"]):
        cycle = stimulus["reset_cycles"] + offset + 1
        sim.set("mem_ready", 0)
        sim.eval()
        valid = sim.get("mem_valid")
        payload = tuple(sim.get(name) for name in payload_names)
        if held is not None and (not valid or payload != held):
            errors.append(f"C{cycle}: request changed before acceptance")
        if valid and countdown is None:
            countdown = wait_cycles
        if valid and countdown == 0:
            addr, wdata, wstrb, instr = payload
            if addr & 3 or addr // 4 not in memory:
                raise ValueError(f"C{cycle}: unmapped/unaligned address 0x{addr:x}")
            rdata = memory[addr // 4]
            sim.set("mem_rdata", rdata)
            sim.set("mem_ready", 1)
            transactions.append({
                "cycle": cycle, "phase": "pre_edge",
                "type": "ifetch" if instr else "store" if wstrb else "load",
                "addr": addr, "wdata": wdata, "wstrb": wstrb, "rdata": rdata,
                "cpu_state": sim.get("cpu_state"), "reg_pc": sim.get("reg_pc"),
            })
            if wstrb:
                for byte in range(4):
                    if wstrb & (1 << byte):
                        mask = 255 << (8 * byte)
                        memory[addr // 4] = (memory[addr // 4] & ~mask) | (wdata & mask)
            countdown = None
            held = None
        elif valid:
            countdown -= 1
            held = payload
        sim.eval()
        samples.append({"cycle": cycle, **{s: sim.get(s) for s in SIGNALS}})
        replay_rows.append([sim.get("mem_ready"), sim.get("mem_rdata")])
        if sim.get("trap"):
            trap_cycles.append(cycle)
        sim.tick()
        if sim.get("trap"):
            trap_cycles.append(cycle)
    checks = score(transactions, memory)
    checks += [
        {"name": "reset_trap", "passed": reset_check["passed"], "actual": reset_check["actual"], "expected": 0},
        {"name": "trap_stable", "passed": not trap_cycles, "actual": trap_cycles, "expected": []},
        {"name": "stalled_payload_stable", "passed": not errors, "actual": errors, "expected": []},
    ]
    scenario = {
        "top": "picorv32",
        "description": f"Generated deterministic replay; {wait_cycles} wait cycles per request.",
        "steps": [
            {"set": inputs}, {"tick": stimulus["reset_cycles"]},
            {"expect": {"signal": "trap", "value": 0}},
            {"set": {"resetn": 1}},
            {"table": {"columns": ["mem_ready", "mem_rdata"], "rows": replay_rows}},
            {"expect": {"signal": "trap", "value": 0}},
        ],
    }
    prefix = f"wait{wait_cycles}"
    save_json(f"{prefix}_scenario.json", scenario)
    save_json(f"{prefix}_pre_edge.json", samples)
    save_json(f"{prefix}_transactions.json", transactions)
    save_json(f"{prefix}_waveform.json", sim.waveform())
    save_json(f"{prefix}_memory.json", memory)
    (OUT / f"{prefix}.vcd").write_text(sim.export_vcd(), encoding="utf-8")
    (OUT / f"{prefix}.txt").write_text(sim.ascii_waveform(signals=SIGNALS), encoding="utf-8")
    replay = run_scenario(source, scenario)
    checks.append({
        "name": "scenario_replay", "passed": replay.passed and replay.waveform == sim.waveform(),
        "actual": replay.passed and replay.waveform == sim.waveform(), "expected": True,
    })
    corrupted = [dict(t) for t in transactions]
    first_store = next(t for t in corrupted if t["type"] == "store")
    first_store["wdata"] ^= 1
    negative = score(corrupted, memory)
    checks.append({
        "name": "negative_store_mutation_detected",
        "passed": any(c["name"] == "store_values" and not c["passed"] for c in negative),
        "actual": [c["name"] for c in negative if not c["passed"]],
        "expected": "includes store_values",
    })
    save_json(f"{prefix}_checks.json", checks)
    pre_waveform = [{"cycle": row["cycle"], "changes": {s: row[s] for s in SIGNALS}} for row in samples]
    widths = {s: sim.width_of(s) for s in SIGNALS}
    (OUT / f"{prefix}_pre_edge.vcd").write_text(to_vcd(widths, pre_waveform), encoding="utf-8")
    (OUT / f"{prefix}_pre_edge.txt").write_text(
        to_ascii_waveform(widths, pre_waveform, signals=SIGNALS), encoding="utf-8"
    )
    if wait_cycles == 0:
        timing_chart(samples, 9, 24, "trial-boot")
        timing_chart(samples, 25, 36, "trial-increment")
    else:
        timing_chart(samples, 9, 24, "trial-wait")
    stores = [t for t in transactions if t["type"] == "store"]
    result = {
        "wait_cycles": wait_cycles, "cycles": stimulus["reset_cycles"] + stimulus["run_cycles"],
        "transactions": len(transactions),
        "ifetches": sum(t["type"] == "ifetch" for t in transactions),
        "loads": sum(t["type"] == "load" for t in transactions),
        "stores": len(stores), "store_values": [t["wdata"] for t in stores],
        "store_cycles": [t["cycle"] for t in stores],
        "final_memory_0x3fc": memory[255], "checks": len(checks),
        "passed": all(c["passed"] for c in checks),
    }
    stamp(prefix, **result)
    return result


def validate_exports() -> list[dict]:
    sys.path.insert(0, str(PROJECT))
    from waveform_viewer.parser.vcd_parser import VCDParser

    checks: list[dict] = []
    for wait in (0, 2):
        prefix = f"wait{wait}"
        waveform = json.loads((OUT / f"{prefix}_waveform.json").read_text(encoding="utf-8"))
        parsed = VCDParser().parse_file(OUT / f"{prefix}.vcd")
        current: dict[str, int] = {}
        comparisons = 0
        mismatch: list[str] = []
        for entry in waveform:
            current.update(entry["changes"])
            for name, value in current.items():
                signal = parsed.get_signal_by_name(name)
                if signal is None or int(signal.get_value_at(entry["cycle"]), 2) != value:
                    mismatch.append(f"C{entry['cycle']}:{name}")
                comparisons += 1
        checks.append({
            "name": f"{prefix}_vcd_roundtrip", "passed": not mismatch,
            "signals": len(parsed.signals), "comparisons": comparisons, "mismatches": mismatch,
        })
    for chart_id in ("trial-boot", "trial-increment", "trial-wait"):
        spec = json.loads((ASSETS / f"{chart_id}.wave.json").read_text(encoding="utf-8"))
        checks.append({"name": chart_id, "passed": True, **validate_spec(spec)})
    save_json("export_checks.json", checks)
    stamp("export_validation", checks=checks)
    return checks


def write_report(summary: dict) -> None:
    provenance = json.loads((OUT / "provenance.json").read_text(encoding="utf-8"))
    entries = [json.loads(line) for line in (OUT / "execution.jsonl").read_text(encoding="utf-8").splitlines()]
    timeline = "".join(
        f"<tr><td>{escape(entry['time'])}</td><td>{escape(entry['stage'])}</td>"
        f"<td><pre>{escape(json.dumps({k: v for k, v in entry.items() if k not in {'time', 'stage'}}, ensure_ascii=False))}</pre></td></tr>"
        for entry in entries
    )
    results = "".join(
        f"<tr><td>{case['wait_cycles']}</td><td>{case['cycles']}</td>"
        f"<td>{case['ifetches']}</td><td>{case['loads']}</td><td>{case['stores']}</td>"
        f"<td>{case['store_values']}</td><td>{case['final_memory_0x3fc']}</td>"
        f"<td>{'13/13 PASS' if case['passed'] else 'FAIL (see checks)'}</td></tr>"
        for case in summary["cases"]
    )
    checks_html = ""
    for wait in (0, 2):
        checks = json.loads((OUT / f"wait{wait}_checks.json").read_text(encoding="utf-8"))
        checks_html += f"<h3>追加待ち {wait} サイクル</h3><table><tr><th>検査</th><th>判定</th><th>実測</th><th>期待</th></tr>"
        checks_html += "".join(
            f"<tr><td>{c['name']}</td><td>{'PASS' if c['passed'] else 'FAIL'}</td>"
            f"<td>{escape(str(c['actual']))}</td><td>{escape(str(c['expected']))}</td></tr>"
            for c in checks
        ) + "</table>"
    transactions = json.loads((OUT / "wait0_transactions.json").read_text(encoding="utf-8"))
    transaction_rows = "".join(
        f"<tr><td>{t['cycle']}</td><td>{t['type']}</td><td>{t['addr']:08x}</td>"
        f"<td>{t['wstrb']:x}</td><td>{t['wdata']:08x}</td><td>{t['rdata']:08x}</td>"
        f"<td>{t['cpu_state']:02x}</td><td>{t['reg_pc']:08x}</td></tr>"
        for t in transactions[:16]
    )
    charts = {chart_id: chart_html(chart_id)
              for chart_id in ("trial-boot", "trial-increment", "trial-wait")}
    export_checks = json.loads((OUT / "export_checks.json").read_text(encoding="utf-8"))
    parameters = json.loads((OUT / "parameters.json").read_text(encoding="utf-8"))
    report = fr"""<!doctype html>
<html lang="ja"><meta charset="utf-8"><title>未知RTLから説明可能な波形へ — PicoRV32試行記録</title>
<style>
body{{font-family:"Yu Gothic",sans-serif;line-height:1.75;max-width:1250px;margin:32px auto;padding:0 24px;color:#182534}}
h1,h2,h3{{line-height:1.4}}h2{{margin-top:42px;border-bottom:2px solid #356aa0}}
table{{border-collapse:collapse;display:block;overflow:auto;margin:16px 0;max-width:100%}}
th,td{{border:1px solid #b9c9d6;padding:6px 10px;text-align:left;vertical-align:top}}
th{{background:#edf4fa}}pre,code{{font-family:Consolas,monospace}}pre{{white-space:pre-wrap;overflow-wrap:anywhere;max-width:830px}}
.chart{{overflow:auto;border:1px solid #ccd;margin:16px 0}}.note{{background:#fff4d8;padding:14px}}
.ok{{background:#e8f5e9;padding:14px}}a{{color:#175bb5}}
@media print{{body{{max-width:none;margin:0}}.chart svg{{width:100%;height:auto}}table{{font-size:9pt}}}}
</style>
<h1>未知RTLから内部動作を説明可能なタイミングチャートへ<br>PicoRV32連続実行試行記録</h1>
<p>実施日: 2026-11-19 / 実行環境: Windows・Python {platform.python_version()} / 時刻: 実行環境のローカル時刻（UTC+09:00）</p>
<p class="ok"><strong>総合判定: {'PASS' if summary['passed'] else 'FAIL'} / 結論:</strong> rtl_lite_simによる分類、駆動用Pythonテストベンチ生成、フルコア実行、
VCD生成、内部信号付きタイミングチャート、解説資料作成まで完了。
待ちなし／追加2サイクル待ちの両ケースで、ロード→加算→ストア→後方分岐を期待値照合した。
ただし既存の自動雛形だけでは停止し、既存イベント抽出だけでは転送を見落としたため、
今回生成したケース専用アダプタで補った。汎用・完全自動の未知RTL解析を達成したものではない。</p>
<p>このHTMLは図・結果・経過を内包し、単体で共有・閲覧できる。再実行には同じディレクトリの
<a href="run_trial.py">run_trial.py</a>とリポジトリ一式が必要。外部通信・追加インストール・RTL本体変更は行っていない。</p>

<h2>1. 対象の確定と証拠保全</h2>
<ul>
<li>依頼の third_party\oicorv32 は存在せず、実在する third_party\picorv32 を対象とした。対象トップ: picorv32。</li>
<li>対象RTL: third_party\picorv32\picorv32.v / Git commit: <code>{provenance['rtl_commit']}</code> / 対象サブリポジトリの変更: なし。</li>
<li>RTL SHA-256: <code>{provenance['rtl_sha256']}</code>。</li>
<li>シミュレータ実装のファイル別SHA-256、Python版、外部ツール探索結果は <a href="provenance.json">provenance.json</a>。</li>
<li>開始前から存在した他作業の変更は触らず、生成物はこの試行ディレクトリに保存。
関連するrtl_lite_simのREADMEに本レポートへの案内と確認済み範囲を追記した。</li>
</ul>
<p>READMEには「フルコア未実行」と「フルコア実行例」が併存し、既存互換性レポートにも古い未対応記述が残っていた。
資料だけで成否を判断せず、保存済み波形を流用せずに対象RTLを再ロード・再実行した。</p>

<h2>2. 実行の時系列</h2>
<ol>
<li>11:39:27頃: 作業ツリーと対象配置を確認。説明書・分類器・ランナー・既存外部RTLケース・公式簡易TBを読んだ。</li>
<li>11:40:30まで: classifyでCPU判定、既存80サイクルメモリ応答ケースを再実行し、30応答・5書込み・trap=0を確認。</li>
<li>11:40〜11:42頃: 雛形実行で停止。最初の保存ではPowerShellの既定文字コードによりUTF-8読込みエラーも発生。
UTF-8保存へ変更後、本質的な停止原因は出力trapへのsetであることを再現した。</li>
<li>続いて既存イベント抽出を評価。30応答の実行に対して抽出転送数0を確認し、クロック前後の観測位相の不一致を特定。</li>
<li>入力方向限定のPython TB、エッジ直前記録、メモリ照合、待ちありケース、CLI再生シナリオ、SVG生成を実装。</li>
<li>以下は最終の再現実行が自動記録した厳密な時刻順ログ。初期調査の時刻は上記の実測メモであり、両者を区別した。</li>
</ol>
<details><summary>最終再現実行ログ（クリックして展開）</summary>
<table><tr><th>時刻</th><th>段階</th><th>実行内容・結果</th></tr>{timeline}</table></details>
<p>機械可読の全経過: <a href="execution.jsonl">execution.jsonl</a>。意図した雛形失敗のstderr:
<a href="template_failure.log">template_failure.log</a>。</p>

<h2>3. RTLの素性: 推測から確認へ</h2>
<p>classifyの主分類は <strong>cpu=1.0</strong>、副分類は datapath=0.85、control=0.80、memory=0.75、
bus=0.55、timing=0.55。これはルールベースのスコアであり、正解確率100%という意味ではない。
根拠は、PC・命令デコード・CPU状態名、32ビットのメモリポート束、IRQ/PCPI、32語のcpuregs配列、
多数の算術演算・条件分岐。名前だけの推測を、ソースの命令デコードと実行されたRV32Iの小プログラムで補強した。</p>
<p>分類器にはpicorv32という名前の優先選択もあるため、未知デザイン一般への分類精度をこの1例で評価できない。
timing分類もdecoded等の部分文字列に影響されるので、映像タイミング回路などとは解釈しない。</p>
<p>方向確認済み入力は clk/resetn、mem_ready/mem_rdata、pcpi_wr/pcpi_rd/pcpi_wait/pcpi_ready、irq。
出力は駆動しない。トップの既定パラメータを使用し、IRQ/PCPI/乗除算/圧縮命令は無効、
リセット開始PC=0。全値は <a href="parameters.json">parameters.json</a>、信号幅と種別は
<a href="signal_info.json">signal_info.json</a>。</p>
<details><summary>主要設定値</summary><pre>{escape(json.dumps({k: parameters[k] for k in ('ENABLE_IRQ', 'ENABLE_PCPI', 'ENABLE_MUL', 'ENABLE_DIV', 'COMPRESSED_ISA', 'PROGADDR_RESET', 'REGS_INIT_ZERO')}, indent=2))}</pre></details>

<h2>4. 生成したテストベンチと期待動作</h2>
<p>このシミュレータはVerilogのinitial/#delay TBではなく、Python Simulator APIまたはJSON刺激で駆動する。
今回の生成TBは <a href="run_trial.py">run_trial.py</a> の simulate。
既存の6命令fixtureを読み、公式 testbench_ez.v の命令列と目視照合した。
従って、ISAや正しいプログラムを完全に未知RTLから自律発見したわけではない。</p>
<table><tr><th>PC(hex)</th><th>機械語(hex)</th><th>意味</th></tr>
<tr><td>00</td><td>3fc00093</td><td>addi x1,x0,1020: データ領域0x3fcを指す</td></tr>
<tr><td>04</td><td>0000a023</td><td>sw x0,0(x1): カウンタを0にする</td></tr>
<tr><td>08</td><td>0000a103</td><td>lw x2,0(x1): カウンタを読む</td></tr>
<tr><td>0c</td><td>00110113</td><td>addi x2,x2,1</td></tr>
<tr><td>10</td><td>0020a023</td><td>sw x2,0(x1): 加算結果を書き戻す</td></tr>
<tr><td>14</td><td>ff5ff06f</td><td>jal x0,-12: PC=08へ戻る</td></tr></table>
<ul>
<li>resetn=0で8 tick、その後1へ解除し160 tick実行。未使用入力は0。clkは0のまま、tick()が論理的クロック更新を進める。</li>
<li>メモリのアドレスはバイト単位、JSONのwordsキーは32ビット語インデックス。
命令語0〜5、データ語255のみマップし、未マップまたは非整列アクセスは例外で明示停止する。</li>
<li>0x3fcを事前に0に初期化した。実プログラムも最初に0を書き、未初期化データへの依存を避ける。</li>
<li>要求発見後、追加待ち0または2サイクルでreadyを返す。ready=1で受理するエッジ直前の
valid/address/data/strbを保存。1応答につき1回だけ書込み、4レーンのバイトマスクを適用。</li>
<li>待機中のvalidと要求ペイロード保持、全期間trap=0、ストア値0,1,2,…、
ロード値0,1,2,…、ストア先0x3fc・mask=f、最初の6命令フェッチ順、後方分岐反復、
最終メモリ値を照合。固定160サイクル内に最低4ストア・3ロードの進捗を要求。</li>
<li>全入力列からJSON TBも生成し、既存run_scenarioで再生して<strong>全波形差分の一致</strong>を確認。
さらに最初のストア記録を意図的に1ビット壊し、store_values検査が失敗することを確認。
これは検査器の負例試験であり、実RTLを壊した試験ではない。</li>
</ul>

<h2>5. 実測結果</h2>
<table><tr><th>追加待ち</th><th>総tick</th><th>命令fetch</th><th>load</th><th>store</th>
<th>store値(10進)</th><th>最終[0x3fc]</th><th>検査</th></tr>{results}</table>
<p>待ちなしは計60転送、追加2サイクル待ちは計34転送。
両方とも同じ命令列・データ列を保ち、待ちによって進捗のみ遅くなる。
ストア受理サイクルは待ちなしで19,32,48,64,…,160、待ちありで27,50,78,106,134,162。
測定窓終了時に未完了要求が残ることは許容し、受理した転送だけを数える。</p>
<details><summary>各ケースの全検査と実測値</summary>{checks_html}</details>
<p>既存80サイクルのbaselineも3検査PASSだが、「応答&gt;0」とtrapだけではCPUが正しく加算した証明にならない。
上表は別途生成TBでデータと進捗まで確認した結果。</p>

<h2>6. タイミングチャートによる内部動作の説明</h2>
<p class="note"><strong>重要:</strong> 以下の図は、入力ready/rdataを設定し組合せ評価した後の
<strong>エッジ直前(pre-edge)</strong>の観測値。C19は19回目のtick直前を意味する。
全バス表示は16進。WaveDromのaccepted (Cn)行が1の列でvalid &amp; readyが成立し受理される。
図の時間は実測のnsやゲート遅延ではなくサイクル番号であり、物理クロックを創作していない。</p>
<h3>6.1 起動・初回ストア・ロード（C9〜24）</h3>
<div class="chart">{charts['trial-boot']}</div>
<ul>
<li>C11: PC=0の命令を受理。cpu_state=40(hex、fetch)から20(ld_rs1)、08(exec)を経てfetchへ戻る。</li>
<li>C15直前: cpuregs_write=1、latched_rd=1、cpuregs_wrdata=3fc。
このエッジでx1への書込みが予定される。後続の0x3fcアクセスもその値を裏付ける。</li>
<li>C17: PC=8の命令をプリフェッチする一方、reg_pc=4、cpu_state=02(stmem)。
mem_addrは「現在実行中のPC」と常に一致しない。</li>
<li>C19: mem_instr=0、mem_addr=3fc、mem_wstrb=f、mem_wdata=0を受理。初期カウンタ書込み。</li>
<li>C22: 次のaddiをプリフェッチ。C24: cpu_state=01(ldmem)で0x3fcから0をロード。</li>
</ul>
<h3>6.2 インクリメント・ストア・後方ジャンプ（C25〜36）</h3>
<div class="chart">{charts['trial-increment']}</div>
<ul>
<li>C25直前: x2へ0のロード結果を書き込む。C28直前: x2へ1のALU結果を書き込む。</li>
<li>C32: 0x3fcへ1をストア。C34直前にはreg_pc=14、reg_next_pc=08となる。
cpuregs_writeが1でもlatched_rd=0の場合はx0宛なので、通常レジスタ更新と同一視しない。</li>
<li>C35: アドレス08を再フェッチし、同じループへ戻った。以後のストア値2,3,…をスコアボードで確認。</li>
</ul>
<h3>6.3 追加待ち2サイクル（C9〜24）</h3>
<div class="chart">{charts['trial-wait']}</div>
<p>要求中のvalidとアドレスを保ちながらreadyを待つ。最初の受理はC13へ遅延する。
波形の見た目だけでなく、待機中のペイロード保持チェックも全期間PASS。</p>
<p>cpu_stateの対応: 80=trap、40=fetch、20=ld_rs1、10=ld_rs2、08=exec、04=shift、02=stmem、01=ldmem
（ソースのlocalparamから対応付け）。「CPU状態」を命令リタイア信号と混同しない。</p>
<details><summary>最初の16転送（全数はJSONに保存）</summary>
<table><tr><th>受理C</th><th>種別</th><th>addr</th><th>strb</th><th>wdata</th><th>rdata</th><th>cpu_state</th><th>reg_pc</th></tr>
{transaction_rows}</table><p>storeでrdataが表示されても、それはTBが返した書込み前の値であり、CPUのロード完了を意味しない。</p></details>

<h2>7. 波形出力と検証の範囲</h2>
<ul>
<li><a href="wait0.vcd">wait0.vcd</a> / <a href="wait2.vcd">wait2.vcd</a>:
シミュレータ標準出力、内部信号を含む268信号、cycle=0〜168の<strong>エッジ更新後</strong>波形。</li>
<li><a href="wait0_pre_edge.vcd">wait0_pre_edge.vcd</a> / <a href="wait2_pre_edge.vcd">wait2_pre_edge.vcd</a>:
図と同じ位相の21信号、C9〜168。標準VCDとはサンプル位相が異なり、reset期間は含めない。</li>
<li><a href="wait0_pre_edge.json">wait0_pre_edge.json</a> / <a href="wait0_transactions.json">wait0_transactions.json</a>:
位相を明記した分析用データ。wait2にも同じ形式がある。ASCII表も保存した。</li>
<li>標準VCDを同梱ビューアのVCDParserで再読込みし、JSON差分を復元した<strong>全信号・全記録時点</strong>と比較。
両ケースとも一致。図はWaveJSONに変換し、0/1・バス値を復号して元サンプルとの一致を検査した。
描画は同梱の公式WaveDrom 3.8.0がブラウザー内で行う。</li>
<li>同一シミュレータでのJSON再生一致は再現性の確認であって、独立したRTL意味論の正しさの証明ではない。</li>
<li>既存の分類・C4/C5イベント・シナリオランナー・VCD出力テスト4本を直接実行し、すべて成功。
生成JSON 2本はCLIでも再実行し、いずれも成功した。各コマンドのログと終了コードは実行時系列に保存した。</li>
</ul>
<details><summary>出力検証の数値</summary><pre>{escape(json.dumps(export_checks, ensure_ascii=False, indent=2))}</pre></details>
<p class="note">標準VCDのtimescaleは実装の既定1nsだが、timestampは単にtick番号。
clk=0固定でもtickが順序回路を進める。したがってクロック実波形・半周期・セットアップ/ホールド・
非同期挙動・X/Zはこの波形から主張できない。またcpuregs配列の各要素は標準波形対象外なので、
書込みポートと後続ロード/ストアを根拠とし、全汎用レジスタを直接観測したとはしない。</p>

<h2>8. 停止要因・誤判定リスクと改善案</h2>
<table><tr><th>症状／再現事実</th><th>今回の処置</th><th>フロー・実装改善案</th></tr>
<tr><td>生成雛形のsetに全ポートが入り、trapでKeyError。reset解除とプログラムもない。</td>
<td>入力方向をトップのポート情報で確認し、CPU専用TBを生成。</td>
<td><strong>P0:</strong> 分類IRにdirection/reset極性/clock情報を保持。出力駆動を生成時に禁止。
「雛形あり」と「実行可能TBあり」を区別し、reset assert→releaseと有効なブートイメージを必須にする。</td></tr>
<tr><td>既存メモリ応答30件に対し、既存extract_events_for_classificationの転送数が0。</td>
<td>ready入力確定後・tick前にvalidと同時採取し、専用転送台帳を保存。</td>
<td><strong>P0:</strong> 信号波形とは別にエッジ基準のイベントIRを定義し、pre/post位相を付与。
readyモデル・VCD・抽出器を同じサンプリング規約へ統一。抽出件数と応答件数を照合する統合テストを追加。</td></tr>
<tr><td>終了コード0、trap=0、転送&gt;0だけでは算術誤りや同一命令反復を見逃す。</td>
<td>既知プログラムのデータ列・アドレス・分岐進捗・待機保持を照合し、負例も確認。</td>
<td><strong>P0:</strong> 成功条件を分類別の機能カバレッジと期待値にする。
チェック0件の成功を禁止し、タイムアウト・未マップアクセス・進捗停止を異常として返す。</td></tr>
<tr><td>PowerShell保存の既定文字コードでUTF-8読込みが失敗。</td>
<td>subprocessをUTF-8でキャプチャし、Path.write_text(encoding="utf-8")で保存。</td>
<td><strong>P1:</strong> CLIに明示的JSON出力先を設け、OSシェルの既定エンコードに依存しない。</td></tr>
<tr><td>RTL自体は読み込めても、2値・初期値0・簡易スケジューラのため標準Verilogと同値か未証明。</td>
<td>テスト対象を既定構成・小プログラム・同期単一クロックに限定し、断定範囲を明記。</td>
<td><strong>P0:</strong> Icarus/Verilator等の標準シミュレータと同一プログラム・同一wait規約で差分実行。
最初に異なる転送/PC/書込みを抽出。未知構文や未解決設定は黙って無視せず診断する。</td></tr>
<tr><td>iverilog/vvp/verilator/yosysは今回のPATHでは見つからず、独立照合は未実施。</td>
<td>追加インストールせず、lite内の再生と出力整合性まで検証した。</td>
<td><strong>P1:</strong> 別途承認された環境で標準シミュレータを準備し、一般Verilog TBへ同じ刺激を出力。
公式testbench_ez.vを基準にreset=8・run=160へ合わせ、受理サイクルとデータを比較する。</td></tr>
<tr><td>素性の推定からISA・メモリマップ・期待値までを分類器だけでは決められない。</td>
<td>同梱資料・公式TB・ソース確認による人手/エージェントの意味付けを介在させた。</td>
<td><strong>P1:</strong> 不明事項と根拠を中間IRに保持し、既知プロトコルアダプタを選択。
ISA/リセットベクタが不明なら刺激を捏造せず、必要情報を明示して止める。</td></tr>
</table>
<p>本試行はシミュレータ本体の改善まで拡大せず、停止症状を再現ログとして残した。
文書の互換性記述も本レポートと対象ハッシュを優先して読む必要がある。</p>

<h2>9. 推奨する汎用フローの定義</h2>
<p><strong>入力保全 → 構文/設定プリフライト → 分類・不明事項IR → プロトコル/機能契約 →
入力専用TB生成 → 有限サイクル実行 → エッジイベント＋波形 → オラクル照合 →
説明可能な区間選択 → 根拠付き資料</strong></p>
<ol>
<li>ファイル一覧・ハッシュ・top・define/include・パラメータ・ライセンスを固定する。</li>
<li>パース成功を意味論対応済みと同一視しない。未対応構文、初期化、クロック数を事前診断する。</li>
<li>分類結果は確率でなく仮説として扱い、ポート方向・reset・バス契約・メモリマップを確認する。</li>
<li>分類別の最小機能課題を定義する。CPUなら小プログラムとデータ署名、FIFOならpush/pop順序、
演算器なら入力出力対応を与える。不明仕様は不明と保持する。</li>
<li>リセット、通常、待機/境界の少数シナリオを生成し、assert・期待値・進捗期限を必須にする。</li>
<li>エッジ直前の受理イベント、更新後の状態、TB入力を位相付きで記録。各イベントを元波形へ戻れる形にする。</li>
<li>機能検査を通った範囲だけを図にする。書込み許可・宛先・データ・状態遷移・外部転送を同時提示する。</li>
<li>既知の参照シミュレータとの照合がない場合は未検証範囲を明記し、実行経過と再現手順を同じ資料へ収める。</li>
</ol>

<h2>10. 再実行・成果物</h2>
<p>リポジトリルートで、既存のセットアップ済み仮想環境を使用する。</p>
<pre>.\rtl_lite_sim\.venv\Scripts\python.exe .\rtl_lite_sim\external_cases\picorv32\flow_trial_20261119\run_trial.py</pre>
<p>終了コード0が試行全体成功。template_failureだけは意図した終了コード1であり、外側では期待した失敗として記録する。
実際の検査失敗はsummaryのpassed=falseと終了コード1で通知し、例外は隠さない。
再実行はこのディレクトリの生成出力を更新する。</p>
<p>生成JSON TBをCLIで単独実行する場合:</p>
<pre>.\rtl_lite_sim\.venv\Scripts\python.exe -m rtlsim run .\third_party\picorv32\picorv32.v `
  .\rtl_lite_sim\external_cases\picorv32\flow_trial_20261119\wait0_scenario.json --top picorv32 `
  --vcd .\rtl_lite_sim\external_cases\picorv32\flow_trial_20261119\replay.vcd</pre>
<p>このJSONは元の設定・決定的実行用の再生入力であり、別のRTLやパラメータにそのまま適用する適応型メモリではない。
適応型TBはrun_trial.py側を使用する。</p>
<ul>
<li>入口: このREPORT.html（図を内包）。スクリプト: <a href="run_trial.py">run_trial.py</a>。</li>
<li>分類: <a href="classification.json">classification.json</a>、未修正雛形: <a href="template.json">template.json</a>。</li>
<li>刺激: <a href="stimulus.json">stimulus.json</a>、<a href="wait0_scenario.json">wait0_scenario.json</a>、
<a href="wait2_scenario.json">wait2_scenario.json</a>。</li>
<li>判定: <a href="summary.json">summary.json</a>、<a href="wait0_checks.json">wait0_checks.json</a>、
<a href="wait2_checks.json">wait2_checks.json</a>、<a href="export_checks.json">export_checks.json</a>。</li>
<li>WaveDrom JSON: <a href="wavejson/trial-boot.wave.json">起動</a>、
<a href="wavejson/trial-increment.wave.json">加算ループ</a>、
<a href="wavejson/trial-wait.wave.json">待機</a>。
<a href="WAVEDROM_VIEWER.html">ローカルviewer</a>で編集・再描画・SVG保存が可能。外部通信は不要。</li>
</ul>
<p><strong>確認できた範囲:</strong> PicoRV32既定構成の小さなRV32I命令列について、
rtl_lite_sim内で一貫した内部状態遷移とバス動作が得られ、機能期待値に一致した。
ISA全体、IRQ、例外系、乗除算、圧縮命令、全パラメータ構成、標準Verilogとの完全等価性は未検証。</p>
<h2>11. 追加対応 — 各資料の図をWaveDromへ統一</h2>
<ol>
<li>最初のSVG資料に続いて、<a href="WAVEFORM_DETAIL_WAIT0.html">内部挙動詳細</a>と
<a href="CPU_TOP_OVERVIEW_WAIT0.html">CPU TOP概略</a>を作成した。</li>
<li>共有・編集可能な表現にするため、本資料3図・詳細4図・概略4図を標準WaveJSONへ変換した。
PRE/POSTの値と受理イベントを別の行に保持し、クロック波形は補わない。
カウンター図はstoreイベント列に変更し、非等時間軸であることを明記した。</li>
<li>公式WaveDrom 3.8.0を固定し、npm配布アーカイブのSHA512を照合して描画エンジンを同梱した。
<a href="wavedrom_vendor/provenance.json">取得元・完全性記録</a>とMITライセンスを保持する。
HTMLは描画エンジンとJSONを内包し、JavaScript有効のブラウザーで外部通信なく閲覧できる。</li>
<li>各図のJSON展開欄と<a href="WAVEDROM_VIEWER.html">ローカルviewer</a>を追加した。
再生成時に値の往復変換と既存のシミュレーション検査を実施する。
変換用の重点テストは<a href="test_wavedrom_support.py">test_wavedrom_support.py</a>。</li>
</ol>
<h2>12. rtl_lite_sim本体への反映（試行後）</h2>
<p>本試行で見つかった改善案のうち、本体側の次の3点を反映した。第1〜10節は反映前の本体での観測記録であり、
再実行ではtemplate_failure.logの原因が変わる（記録はexecution.jsonlのtemplate_failure_kind）。</p>
<ul>
<li>雛形の<code>set</code>は入力ポートのみ（出力<code>trap</code>のKeyErrorを解消）。存在しない期待信号は出力せずnotesに警告。</li>
<li>CPU雛形はactive-lowリセットを初期tick後に解除。PicoRV32では雛形がそのまま実行され2転送を観測する。
空メモリは不正命令となりtrap=1なので、期待値とプログラムは利用者が埋める前提。</li>
<li><code>Simulator.pre_edge_waveform()</code>/<code>RunResult.pre_edge_waveform</code>を追加し、
<code>extract_events_for_classification(..., pre_edge_waveform)</code>で受理転送を数える。
既存30応答の基準実行で修正前0件→修正後はpre_edge抽出で転送を検出する。結果は
<a href="baseline_events_pre_edge.json">baseline_events_pre_edge.json</a>。
引数省略時は従来動作に<code>transaction_sampling: post_edge</code>と警告を付ける。</li>
</ul>
</html>"""
    (OUT / "REPORT.html").write_text(finish_document(report, "REPORT.html"), encoding="utf-8")


def main() -> int:
    (OUT / "execution.jsonl").write_text("", encoding="utf-8")
    source = RTL.read_text(encoding="utf-8")
    stamp("start", python=platform.python_version(), rtl=str(RTL))
    commit = command("rtl_commit", ["git", "-C", str(RTL.parent), "rev-parse", "HEAD"]).strip()
    dirty = command("rtl_status", ["git", "-C", str(RTL.parent), "status", "--short"]).strip()
    tools = {name: shutil.which(name) for name in ("iverilog", "vvp", "verilator", "yosys")}
    simulator_sources = PROJECT / "src" / "rtlsim"
    save_json("provenance.json", {
        "rtl_commit": commit, "rtl_dirty": dirty,
        "rtl_sha256": hashlib.sha256(RTL.read_bytes()).hexdigest(),
        "python": sys.version, "external_tools_in_path": tools,
        "simulator_sha256": {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(simulator_sources.iterdir()) if p.suffix in {".py", ".lark"}
        },
    })
    classification = classify_rtl(source, top="picorv32")
    save_json("classification.json", classification.to_dict())
    template = recommend_scenario_template(classification)
    save_json("template.json", template)
    stamp("classification", primary=classification.primary_type, scores=classification.scores)
    if classification.primary_type != "cpu":
        raise ValueError("This case-specific CPU harness requires a CPU classification")
    sim = Simulator()
    sim.load(source, top="picorv32")
    save_json("signal_info.json", sim.signal_info())
    save_json("parameters.json", parse_source(source)["picorv32"].parameters)
    command("template_failure", [
        sys.executable, "-m", "rtlsim", "run", str(RTL), str(OUT / "template.json")
    ], expected_exit=1)
    failure = (OUT / "template_failure.log").read_text(encoding="utf-8")
    legacy_template = "KeyError:" in failure and "'trap'" in failure
    if not legacy_template and "KeyError:" in failure:
        raise RuntimeError("Template failed for a different reason; inspect template_failure.log")
    # 修正後のrtlsimでは雛形は実行でき、空メモリ(不正命令)のためtrap期待だけが失敗する
    stamp("template_failure_kind", kind="legacy_keyerror" if legacy_template else "empty_program_expectation")
    fixture = json.loads((OUT.parent / "picorv32_ez_memory.json").read_text(encoding="utf-8"))
    baseline = run_scenario(source, fixture)
    save_json("baseline_checks.json", baseline.checks)
    (OUT / "baseline.log").write_text(
        "API run_scenario: existing 80-cycle memory fixture\n"
        + json.dumps(baseline.checks, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    save_json("baseline.json", baseline.waveform)
    (OUT / "baseline.vcd").write_text(baseline.simulator.export_vcd(), encoding="utf-8")
    events = extract_events_for_classification(classification, baseline.waveform)
    save_json("baseline_events.json", events)
    fixed_events = extract_events_for_classification(
        classification, baseline.waveform, baseline.pre_edge_waveform)
    save_json("baseline_events_pre_edge.json", fixed_events)
    stamp("baseline", passed=baseline.passed, checks=baseline.checks,
          extracted_transactions=len(events["transactions"]),
          pre_edge_transactions=len(fixed_events["transactions"]))
    program = next(step["memory_model"]["words"] for step in fixture["steps"] if "memory_model" in step)
    stimulus = {
        "origin": "Existing ez_memory fixture; cross-checked against upstream testbench_ez.v",
        "reset_cycles": 8, "run_cycles": 160, "wait_cycles_cases": [0, 2],
        "words": {key: f"0x{int(value.split('h')[1], 16):08x}" for key, value in program.items()},
    }
    stimulus["words"]["255"] = "0x00000000"
    save_json("stimulus.json", stimulus)
    results = [simulate(source, stimulus, wait) for wait in stimulus["wait_cycles_cases"]]
    export_checks = validate_exports()
    for wait in (0, 2):
        command(f"cli_wait{wait}", [
            sys.executable, "-m", "rtlsim", "run", str(RTL),
            str(OUT / f"wait{wait}_scenario.json"), "--top", "picorv32",
        ])
    for test in ("test_classify", "test_classify_c4_c5", "test_phase6_runner",
                 "test_phase8_waveform_export"):
        command(test, [sys.executable, str(PROJECT / "tests" / f"{test}.py")])
    summary = {"baseline_passed": baseline.passed, "cases": results,
               "passed": baseline.passed and all(result["passed"] for result in results)
               and all(check["passed"] for check in export_checks)}
    save_json("summary.json", summary)
    stamp("finish", passed=summary["passed"])
    write_report(summary)
    return 0 if summary["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
