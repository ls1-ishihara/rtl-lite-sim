"""Explain the preserved wait0 waveform; no RTL simulation is performed here."""
from __future__ import annotations

import csv
import hashlib
import json
from collections import Counter
from datetime import datetime
from html import escape
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(ROOT / "rtl_lite_sim"))

from waveform_viewer.parser.vcd_parser import VCDParser
from wavedrom_support import finish_document, rows_chart, slug

STATES = {0: "initial", 64: "fetch", 32: "ld_rs1", 16: "ld_rs2", 8: "exec",
          4: "shift", 2: "stmem", 1: "ldmem", 128: "trap"}
PROGRAM = {
    0: ("addi x1,x0,1020", 0x3FC00093),
    4: ("sw x0,0(x1)", 0x0000A023),
    8: ("lw x2,0(x1)", 0x0000A103),
    12: ("addi x2,x2,1", 0x00110113),
    16: ("sw x2,0(x1)", 0x0020A023),
    20: ("jal x0,-12", 0xFF5FF06F),
}
NOTES = {
    8: "リセット最終サンプル。CPU=fetch、PC=0、メモリ要求なし。",
    9: "リセット解除後、mem_do_rinst=1。look-ahead読出し要求が先行。",
    10: "最初の命令要求を登録。mem_valid=1、mem_instr=1、addr=0。",
    11: "addi x1を受理。一次デコードとdecoder_trigger=1。CPUはまだfetch。",
    12: "addi x1を開始。即値=3fc、latched_rd=1。PC+4と次命令先読みを設定。",
    13: "x0=0と即値3fcを演算オペランドへ。ALU=3fc。次のswを要求。",
    14: "sw命令を受理しつつaddiの演算結果をalu_out_qへ保持。x1書込み許可が立つ。",
    15: "x1へ3fcを書込み、同じエッジでsw x0を開始。decoded_rdとlatched_rdは0へ。",
    16: "x1=3fc、x0=0を読む。stmemへ入り、lwを先読み。",
    17: "lw命令受理。CPUはswを継続し、mem_do_wdataを設定。",
    18: "先読みlwの詳細デコード完了。実バスは0x3fcへのstore要求。",
    19: "0x3fcへ0をstore。fetchへ戻り、pseudo_triggerで先読み済みlwを再利用。",
    20: "lwを開始。mem_rdata_qはstore時の0だが、lwのデコードは保持される。",
    21: "x1=3fcを読みldmemへ。次のaddi x2を先読み。",
    22: "addi x2を先読み受理。ロード用mem_do_rdataを設定。",
    23: "先読みaddiの即値=1が確定。実バスは0x3fcへのload要求。",
    24: "0をloadしreg_outへ。latched_stalu=0でreg_out経路を選択。pseudo_trigger=1。",
    25: "x2へロード値0を書込み、同時にaddi x2を開始。",
    26: "reg_op1=0、reg_op2=1、alu_out=1。次のsw命令を要求。",
    27: "swを先読み受理。alu_out_q=1だがreg_out=0d。選択されるのはalu_out_q。",
    28: "x2へ1を書込み、同じエッジでsw x2を開始。",
    29: "x1=3fc、x2=1を読みstmemへ。jalを先読み。",
    30: "jalを先読み受理。decoded_imm_j=fffffff4。store発行準備。",
    31: "0x3fcへ1のstore要求。詳細デコードでも負のJ即値が保持される。",
    32: "1をstore。fetchへ戻りpseudo_trigger=1。jalのデコードを再利用。",
    33: "jalをfetch状態のまま処理。reg_pc=14、reg_next_pc=08、latched_branch=1。",
    34: "PC=08へ更新。リンク値18の書込み許可は出るが、rd=0なので書込みを抑止。",
    35: "分岐先08のlwを再フェッチ。分岐先の命令受理であって命令開始ではない。",
    36: "2回目のlwを開始。以降、4命令ループが16 tick周期で反復。",
    160: "9をstore。データメモリ[0x3fc]=9。",
    161: "9回目のjalを処理。次PCを08へ。",
    162: "x0宛リンク値の書込みを抑止。分岐先読出しを要求。",
    163: "10回目のlwを命令フェッチ。",
    164: "10回目のlw開始。count_instr=39。",
    165: "ldmemへ。次のaddiを先読み。",
    166: "40件目の命令フェッチ。これはまだ開始されていないaddi。",
    167: "0x3fcへのload要求。",
    168: "9のload受理。reg_out=9、書込み許可=1。実際の次の書込みエッジは記録外。",
}


def load_json(name: str):
    return json.loads((HERE / name).read_text(encoding="utf-8"))


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def table(headers: list[str], rows: list[list[object]]) -> str:
    return "<table><thead><tr>" + "".join(f"<th>{escape(h)}</th>" for h in headers) + (
        "</tr></thead><tbody>" + "".join(
            "<tr>" + "".join(f"<td>{escape(str(value))}</td>" for value in row) + "</tr>"
            for row in rows
        ) + "</tbody></table>"
    )


def waveform(title: str, phase: str, rows: dict[int, dict], start: int, end: int,
             names: list[str], binary: set[str], accepted: set[int]) -> str:
    return rows_chart(
        f"wave-{slug(title)}-{phase.lower()}-{start}-{end}", title, phase,
        rows, start, end, names, binary, accepted,
    )


def main() -> None:
    provenance = load_json("provenance.json")
    rtl = ROOT / "third_party" / "picorv32" / "picorv32.v"
    if sha(rtl) != provenance["rtl_sha256"]:
        raise ValueError("RTL differs from the original experiment; source explanation must be reviewed")
    data = VCDParser().parse_file(HERE / "wait0.vcd")
    signals = {signal.name: signal for signal in data.signals}
    post = {
        c: {name: int(signal.get_value_at(c), 2) for name, signal in signals.items()}
        for c in range(169)
    }
    expected: dict[str, int] = {}
    deltas = {e["cycle"]: e["changes"] for e in load_json("wait0_waveform.json")}
    comparisons = 0
    for c in range(169):
        expected.update(deltas.get(c, {}))
        if post[c] != expected:
            raise ValueError(f"Original VCD and JSON disagree at P{c}")
        comparisons += len(expected)
    pre = {r["cycle"]: {k: v for k, v in r.items() if k != "cycle"}
           for r in load_json("wait0_pre_edge.json")}
    info = load_json("signal_info.json")
    for c, row in pre.items():
        for name, value in row.items():
            if info[name]["kind"] == "register" and post[c - 1][name] != value:
                raise ValueError(f"Pre/post register continuity failed at C{c}:{name}")
    transactions = load_json("wait0_transactions.json")
    recovered = []
    for c, row in pre.items():
        if row["mem_valid"] and row["mem_ready"]:
            recovered.append({
                "cycle": c, "phase": "pre_edge",
                "type": "ifetch" if row["mem_instr"] else "store" if row["mem_wstrb"] else "load",
                "addr": row["mem_addr"], "wdata": row["mem_wdata"], "wstrb": row["mem_wstrb"],
                "rdata": row["mem_rdata"], "cpu_state": row["cpu_state"], "reg_pc": row["reg_pc"],
            })
    if recovered != transactions:
        raise ValueError("Transfer ledger disagrees with pre-edge samples")
    writes = []
    launches = []
    used_fetches: set[int] = set()
    fetches = [t for t in transactions if t["type"] == "ifetch"]
    for c in range(9, 169):
        before, after = post[c - 1], post[c]
        if pre[c]["cpuregs_write"]:
            writes.append({
                "cycle": c, "rd": before["latched_rd"], "data": pre[c]["cpuregs_wrdata"],
                "effective": bool(pre[c]["resetn"] and before["latched_rd"]),
                "latched_stalu": before["latched_stalu"], "latched_branch": before["latched_branch"],
            })
        if after["count_instr"] != before["count_instr"]:
            pc = after["reg_pc"]
            fetch = next(
                t for t in fetches if t["addr"] == pc and t["cycle"] <= c
                and t["cycle"] not in used_fetches
            )
            used_fetches.add(fetch["cycle"])
            mnemonic, opcode = PROGRAM[pc]
            if fetch["rdata"] != opcode:
                raise ValueError(f"Wrong opcode fetched for PC {pc:x}")
            launches.append({
                "cycle": c, "pc": pc, "instruction": mnemonic, "fetch_cycle": fetch["cycle"],
                "count_instr": after["count_instr"], "pseudo_before": before["decoder_pseudo_trigger"],
            })
    checks: list[dict] = []

    def check(label: str, actual: object, value: object) -> None:
        checks.append({"claim": label, "actual": actual, "expected": value, "passed": actual == value})

    claims = [
        (9, {"mem_la_read": 1, "mem_la_addr": 0}),
        (10, {"mem_valid": 1, "mem_instr": 1}),
        (11, {"decoder_trigger": 1, "decoded_rd": 1}),
        (12, {"cpu_state": 32, "decoded_imm": 1020, "latched_rd": 1}),
        (13, {"reg_op1": 0, "reg_op2": 1020, "alu_out": 1020}),
        (14, {"alu_out_q": 1020, "decoded_rd": 0, "latched_rd": 1, "cpuregs_write": 1}),
        (17, {"cpu_state": 2, "decoded_rd": 2, "latched_rd": 0, "mem_do_wdata": 1}),
        (18, {"instr_lw": 1, "mem_state": 2}),
        (19, {"decoder_trigger": 1, "decoder_pseudo_trigger": 1, "mem_rdata_q": 0}),
        (20, {"instr_lw": 1, "latched_rd": 2, "cpu_state": 32}),
        (23, {"decoded_imm": 1, "instr_addi": 1, "mem_do_rdata": 1}),
        (24, {"reg_out": 0, "latched_store": 1, "latched_stalu": 0}),
        (26, {"reg_op1": 0, "reg_op2": 1, "alu_out": 1}),
        (27, {"alu_out_q": 1, "reg_out": 13, "latched_stalu": 1, "decoded_rd": 0, "latched_rd": 2}),
        (29, {"reg_op1": 1020, "reg_op2": 1, "cpu_state": 2}),
        (30, {"decoded_imm_j": 0xFFFFFFF4, "decoded_rs1": 31, "decoded_rs2": 21}),
        (33, {"reg_pc": 20, "reg_next_pc": 8, "latched_branch": 1, "cpuregs_wrdata": 24}),
        (34, {"reg_pc": 8, "latched_rd": 0, "cpu_state": 64}),
        (168, {"reg_out": 9, "cpuregs_write": 1, "latched_rd": 2,
               "count_instr": 39, "count_cycle": 160}),
    ]
    for c, fields in claims:
        for name, value in fields.items():
            check(f"P{c}.{name}", post[c][name], value)
    for c, rd, value in ((15, 1, 1020), (25, 2, 0), (28, 2, 1), (34, 0, 24)):
        event = next(w for w in writes if w["cycle"] == c)
        check(f"C{c}.write", [event["rd"], event["data"], event["effective"]], [rd, value, rd != 0])
    stores = [t for t in transactions if t["type"] == "store"]
    loads = [t for t in transactions if t["type"] == "load"]
    intervals = [b["cycle"] - a["cycle"] for a, b in zip(stores[1:], stores[2:])]
    check("transfer_count", len(transactions), 60)
    check("ifetch_count", len(fetches), 40)
    check("load_values", [t["rdata"] for t in loads], list(range(10)))
    check("store_values", [t["wdata"] for t in stores], list(range(10)))
    check("steady_store_intervals", intervals, [16] * 8)
    check("first_launches", [e["cycle"] for e in launches[:6]], [12, 15, 20, 25, 28, 33])
    check("launch_count", len(launches), 39)
    check("effective_gpr_writes", sum(w["effective"] for w in writes), 19)
    check("suppressed_x0_writes", sum(not w["effective"] for w in writes), 9)
    check("mem_state_3_not_observed", any(r["mem_state"] == 3 for r in post.values()), False)
    check("trap_entire_waveform", {row["trap"] for row in post.values()} == {0}, True)
    if not all(c["passed"] for c in checks):
        raise ValueError("A documented waveform claim is false: " + json.dumps(
            [c for c in checks if not c["passed"]], ensure_ascii=False))

    cycle_rows = []
    ledger_by_cycle = {t["cycle"]: t for t in transactions}
    writes_by_cycle = {w["cycle"]: w for w in writes}
    for c in range(9, 169):
        before, after = post[c - 1], post[c]
        transfer = ledger_by_cycle.get(c)
        write = writes_by_cycle.get(c)
        event_text = (
            f"{transfer['type']} @{transfer['addr']:03x} "
            f"{transfer['wdata'] if transfer['type'] == 'store' else transfer['rdata']:08x}"
        ) if transfer else "—"
        write_text = (
            f"x{write['rd']}={write['data']:08x}" + ("" if write["effective"] else " (抑止)")
        ) if write else "—"
        cycle_rows.append([
            c, STATES[before["cpu_state"]] + " → " + STATES[after["cpu_state"]],
            f"{before['reg_pc']:02x} → {after['reg_pc']:02x}", event_text, write_text,
            f"{after['decoded_rd']}/{after['latched_rd']}",
            f"{after['decoder_trigger']}/{after['decoder_pseudo_trigger']}",
            NOTES.get(c, "反復区間。転送／命令開始／書込み台帳を参照。"),
        ])
    headers = ["エッジC", "CPU状態 P(C−1)→P(C)", "reg_pc 前→後(hex)", "直前に受理したバス転送",
               "このエッジのGPR書込み", "後 decoded_rd/latched_rd (10進)",
               "後 trigger/pseudo", "解釈"]
    with (HERE / "wait0_detail_cycles.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(headers)
        writer.writerows(cycle_rows)
    evidence = {
        "generated_at": datetime.now().astimezone().isoformat(),
        "source_sha256": {name: sha(HERE / name) for name in (
            "wait0.vcd", "wait0_waveform.json", "wait0_pre_edge.json", "wait0_transactions.json")},
        "rtl_sha256": sha(rtl), "vcd_json_comparisons": comparisons,
        "claim_checks": checks, "instruction_launches": launches, "gpr_write_edges": writes,
        "state_occupancy_P9_P168": dict(Counter(STATES[post[c]["cpu_state"]] for c in range(9, 169))),
        "steady_loop_store_period": intervals,
    }
    (HERE / "wait0_detail_evidence.json").write_text(
        json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    accepted = set(ledger_by_cycle)
    binary = {
        "decoder_trigger", "decoder_pseudo_trigger", "instr_addi", "instr_lw", "instr_sw", "instr_jal",
        "mem_do_prefetch", "mem_do_rinst", "mem_do_rdata", "mem_do_wdata", "cpuregs_write",
        "latched_store", "latched_stalu", "latched_branch", "mem_valid", "mem_ready", "mem_instr",
    }
    charts = [
        ("fig-boot", "起動とx1初期化", waveform(
            "Boot / addi x1", "POST", post, 8, 16,
            ["cpu_state", "reg_pc", "reg_next_pc", "decoder_trigger", "decoded_imm", "decoded_rd",
             "latched_rd", "reg_op1", "reg_op2", "alu_out", "alu_out_q", "latched_stalu",
             "cpuregs_write", "cpuregs_wrdata"], binary, accepted)),
        ("fig-memory", "先読みとデータアクセスの重なり", waveform(
            "Prefetch / store / load", "POST", post, 15, 25,
            ["cpu_state", "reg_pc", "mem_state", "mem_do_prefetch", "mem_do_rinst",
             "mem_do_wdata", "mem_do_rdata", "decoder_trigger", "decoder_pseudo_trigger",
             "mem_rdata_q", "decoded_rd", "latched_rd", "decoded_imm", "reg_out",
             "latched_store", "latched_stalu"], binary, accepted)),
        ("fig-alu", "加算結果の選択とJAL", waveform(
            "Addi / store / jal", "POST", post, 25, 36,
            ["cpu_state", "reg_pc", "reg_next_pc", "reg_op1", "reg_op2", "alu_out",
             "alu_out_q", "reg_out", "decoded_rd", "latched_rd", "decoded_imm_j",
             "latched_store", "latched_stalu", "latched_branch", "cpuregs_write",
             "cpuregs_wrdata"], binary, accepted)),
        ("fig-bus", "受理エッジ直前のメモリバス", waveform(
            "Native memory: accepted BEFORE tick", "PRE", pre, 17, 25,
            ["mem_valid", "mem_ready", "mem_instr", "mem_addr", "mem_wstrb",
             "mem_wdata", "mem_rdata", "cpu_state", "reg_pc"], binary, accepted)),
    ]
    chart_html = {
        key: f'<figure id="{key}"><figcaption>{escape(label)}</figcaption><div class="chart">{svg}</div></figure>'
        for key, label, svg in charts
    }
    launch_table = table(
        ["fetch受理C", "開始C", "PC(hex)", "命令", "開始後count_instr", "開始直前pseudo"],
        [[e["fetch_cycle"], e["cycle"], f"{e['pc']:02x}", e["instruction"],
          e["count_instr"], e["pseudo_before"]] for e in launches],
    )
    write_table = table(
        ["書込みエッジC", "宛先", "データ(hex)", "有効", "直前 stalu/branch"],
        [[w["cycle"], f"x{w['rd']}", f"{w['data']:08x}", "有効" if w["effective"] else "x0なので抑止",
          f"{w['latched_stalu']}/{w['latched_branch']}"] for w in writes],
    )
    transaction_table = table(
        ["受理C", "種別", "addr(hex)", "wstrb(hex)", "wdata(hex)", "rdata(hex)", "直前CPU", "直前reg_pc(hex)"],
        [[t["cycle"], t["type"], f"{t['addr']:03x}", f"{t['wstrb']:x}",
          f"{t['wdata']:08x}", f"{t['rdata']:08x}", STATES[t["cpu_state"]], f"{t['reg_pc']:02x}"]
         for t in transactions],
    )
    state_table = table(
        ["cpu_state(hex)", "状態名", "本波形での役割", "P9〜P168のサンプル数"],
        [[f"{code:02x}", name, role, evidence["state_occupancy_P9_P168"].get(name, 0)]
         for code, name, role in (
             (64, "fetch", "前命令の書込み・次命令開始・JALも処理"),
             (32, "ld_rs1", "レジスタ読出しと命令種別による分岐"),
             (8, "exec", "今回のaddiの演算結果を保持"),
             (2, "stmem", "先読み完了を待ち、データストア"),
             (1, "ldmem", "先読み完了を待ち、データロード"),
             (16, "ld_rs2", "今回はdual-portのため未使用"),
             (4, "shift", "今回はシフト命令なし"),
             (128, "trap", "今回は遷移なし"),
         )],
    )
    render(
        evidence, chart_html, state_table, launch_table, write_table, transaction_table,
        table(headers, cycle_rows[:28]), table(headers, cycle_rows[-9:]),
        table(headers, cycle_rows),
    )
    print(json.dumps({
        "document": "WAVEFORM_DETAIL_WAIT0.html", "vcd_signals": len(signals),
        "vcd_json_value_comparisons": comparisons, "claims_passed": len(checks),
        "launches": len(launches), "effective_gpr_writes": sum(w["effective"] for w in writes),
        "suppressed_x0_writes": sum(not w["effective"] for w in writes),
    }, ensure_ascii=False))


def render(evidence: dict, charts: dict, state_table: str, launch_table: str, write_table: str,
           transaction_table: str, initial_cycles: str, final_cycles: str, all_cycles: str) -> None:
    report = fr"""<!doctype html>
<html lang="ja"><meta charset="utf-8"><title>PicoRV32 wait0波形 — 内部挙動の詳細解説</title>
<style>
body{{font-family:"Yu Gothic",Meiryo,sans-serif;line-height:1.85;max-width:1220px;margin:32px auto;padding:0 24px;color:#192b3d}}
h1,h2,h3{{line-height:1.45}}h2{{margin-top:42px;border-bottom:2px solid #337ab7;padding-bottom:5px}}
table{{border-collapse:collapse;display:block;max-width:100%;overflow:auto;margin:18px 0;font-size:14px}}
th,td{{border:1px solid #b7c8d8;padding:7px 10px;text-align:left;vertical-align:top}}th{{background:#edf4fa}}
thead{{position:sticky;top:0}}.note,.key{{padding:16px;border-left:5px solid #c78818;background:#fff5da}}
.key{{border-color:#2778a9;background:#eaf4fb}}.chart{{overflow:auto;border:1px solid #bbc9d8;background:white}}
figure{{margin:20px 0}}figcaption{{font-weight:bold;margin:8px 0}}code,pre{{font-family:Consolas,monospace}}
pre{{white-space:pre-wrap;overflow-wrap:anywhere;padding:12px;background:#f3f5f7}}
a{{color:#165e9b}}small{{color:#506478}}.toc a{{margin-right:16px;white-space:nowrap}}
details{{margin:18px 0}}summary{{cursor:pointer;font-weight:bold}}
@media print{{body{{margin:0;max-width:none}}.chart{{overflow:visible}}.chart svg{{width:100%;height:auto}}
table{{display:table;font-size:8pt}}details{{break-inside:avoid}}}}
</style>
<h1>PicoRV32動作波形の内部挙動<br>wait0・起動からインクリメントループまでの詳細解説</h1>
<p>対象: 2026-11-19生成の <a href="wait0.vcd">wait0.vcd</a> ／ 268信号、P0〜P168 ／ 作成: {escape(evidence['generated_at'])}</p>
<p class="key"><strong>この波形の要点:</strong>
x1へ0x3fcを設定し、そのアドレスのデータを0で初期化する。
以後は「lw → addi → sw → jal」の4命令を繰り返す。
命令先読みが現在命令の処理に重なるため、外部メモリアドレス、デコーダの出力、実行中PC、書込み先は
同じ命令を指すとは限らない。本資料はこの時間差を中心に、信号の値と制御条件を対応付けて説明する。</p>
<nav class="toc"><a href="#reading">1.読み方</a><a href="#program">2.プログラム</a>
<a href="#structure">3.内部構成</a><a href="#boot">4.起動</a><a href="#store">5.初回store</a>
<a href="#load">6.load</a><a href="#add">7.addi</a><a href="#jump">8.JAL</a>
<a href="#loop">9.反復と終端</a><a href="#pitfalls">10.誤読しやすい点</a>
<a href="#appendix">11.全台帳</a><a href="#evidence">12.検証根拠</a></nav>

<h2 id="reading">1. 観測位相と値の読み方</h2>
<p><strong>Pn</strong>はn回目のtick終了後に保存された標準VCDの値、
<strong>Bn</strong>は同じエッジnの直前にテストベンチ入力を確定して採取した値とする。
<strong>Cn</strong>はその間のエッジで起こる受理・レジスタ更新イベントを表す。</p>
<pre>P(n−1) ── TBがready/rdataを設定 ── Bn ── [エッジCn / tick] ── Pn
       レジスタ状態は同じ                  更新前の値で判断          更新後の観測
       組合せ信号は入力変更で変わり得る</pre>
<p>標準VCDはPnだけを記録するため、受理したエッジ直後にはmem_validが0へ落ちている。
よって標準VCDのPnでvalidとreadyが同時に1でなくても、Cnで転送がなかったとはいえない。
バス受理は保存済みの<a href="wait0_pre_edge.json">直前サンプル</a>と
<a href="wait0_transactions.json">転送台帳</a>で確認した。
Bnのレジスタ値はP(n−1)との連続性を検査済みだが、組合せ信号全般にこの同一視は適用しない。</p>
<p class="note">図のバス値は16進、サイクル番号は10進。
標準VCDの「#27」は本資料のP27であり、実時間27nsを保証しない。
本シミュレータはclk入力を0に置いたままtickで順序回路を進める。
半周期、伝搬遅延、セットアップ/ホールド、X/Z、マルチクロックの説明には使用しない。</p>
<p>以後のWaveDrom図のPOSTはPn、PREはBn。accepted (Cn)行の1は、その番号のCnでバス受理したことを示す。
POST図の同じ行も「直前のエッジに転送があった」というイベント注記であり、更新後のvalid/readyから作ったものではない。
各図にWaveJSONを内包し、公式WaveDrom 3.8.0でローカル描画する。
<a href="WAVEDROM_VIEWER.html">viewer</a>ではJSON編集とSVG保存もできる。</p>

<h2 id="program">2. このRTLに与えたプログラムと動作の到達点</h2>
<pre>PC 00: addi x1,x0,1020   ; x1 = 0x000003fc
PC 04: sw   x0,0(x1)     ; M[0x3fc] = 0
PC 08: lw   x2,0(x1)     ; x2 = M[0x3fc]
PC 0c: addi x2,x2,1      ; x2 = x2 + 1
PC 10: sw   x2,0(x1)     ; M[0x3fc] = x2
PC 14: jal  x0,-12       ; PC = 0x14 - 12 = 0x08; リンク値は捨てる</pre>
{table(["PC/機械語(hex)", "型・使用フィールド", "実効的な演算"], [
    ["00 / 3fc00093", "I型: rd=1, rs1=0, imm=1020", "x1 = 0 + 1020"],
    ["04 / 0000a023", "S型: rs1=1, rs2=0, imm=0", "M[x1+0] = x0"],
    ["08 / 0000a103", "I型: rd=2, rs1=1, imm=0", "x2 = M[x1+0]"],
    ["0c / 00110113", "I型: rd=2, rs1=2, imm=1", "x2 = x2 + 1"],
    ["10 / 0020a023", "S型: rs1=1, rs2=2, imm=0", "M[x1+0] = x2"],
    ["14 / ff5ff06f", "J型: rd=0, imm=−12", "PC = 14−0c = 08; PC+4のリンク値は破棄"],
])}
<p>即値はI型ではbits[31:20]、S型ではbits[31:25]と[11:7]を連結して符号拡張する。
J型はbits[31]・[19:12]・[20]・[30:21]・末尾0の順で再配置して符号拡張する。
JALの実測値fffffff4は符号付き32ビットで−12であり、巨大な正のオフセットではない。</p>
<p>メモリは命令とデータで共用する。mem_instr=1の読出しが命令フェッチ、
mem_instr=0かつmem_wstrb=0がデータロード、mem_wstrb≠0がデータストア。
0x3fcはバイトアドレス、32ビット語インデックスでは255である。</p>
<ul>
<li>リセット8 tick、その後160 tick観測。最初の命令フェッチ受理C11、最初の命令開始C12。</li>
<li>命令フェッチ40件、データload 10件、store 10件。store値は0〜9、最終メモリ値9。</li>
<li>count_instrの増分で観測した命令<strong>開始</strong>は39件。
これは完了数ではない。最後のロードはC168で受理されたが、その結果のGPR書込みエッジは記録外。</li>
<li>既定構成: ENABLE_REGS_DUALPORT=1、TWO_CYCLE_ALU=0、COMPRESSED_ISA=0、
ENABLE_IRQ/ENABLE_PCPI/ENABLE_TRACE=0、PROGADDR_RESET=0。</li>
</ul>
<h3>初回6命令のライフサイクル早見表</h3>
{table(["命令PC", "fetch受理", "命令開始", "オペランド読出し", "exec状態の処理", "データ転送", "GPR書込み／PC確定"], [
    ["00 addi x1", "C11", "C12", "C13", "C14", "—", "C15: x1=3fc"],
    ["04 sw x0", "C14", "C15", "C16", "通らない", "C19: store 0", "GPR書込みなし"],
    ["08 lw x2", "C17", "C20", "C21", "通らない", "C24: load 0", "C25: x2=0"],
    ["0c addi x2", "C22", "C25", "C26", "C27", "—", "C28: x2=1"],
    ["10 sw x2", "C27", "C28", "C29", "通らない", "C32: store 1", "GPR書込みなし"],
    ["14 jal x0", "C30", "C33", "通らない", "通らない", "—", "C34: PC=08、x0宛リンク値は抑止"],
])}
<p>同じエッジに複数行のイベントが重なる。例えばC28は前命令addiの書戻しと次命令swの開始を兼ねる。
先読みフェッチ、命令開始、結果書戻しを一つの「実行時刻」にまとめないことが重要である。</p>
<p>同じRTLの<a href="parameters.json">全パラメータ</a>と
<a href="signal_info.json">信号種別・ビット幅</a>も保存されている。
今回は単一CPU・単一メモリポートの小プログラムを説明しており、他構成の一般的なCPU性能やISA全体を保証しない。</p>

<h2 id="structure">3. 内部構成と信号の役割</h2>
<pre>                         ┌─ 命令: decoded_* / instr_* ─┐
共用メモリ ← mem_* → メモリFSM                     CPU FSM
                         └─ load値 ────────────────┐   │
                                                   ↓   ↓
  cpuregs[xN] → cpuregs_rs1/rs2 → reg_op1/reg_op2 → ALU → alu_out_q
       ↑                                           │      │
       └──── cpuregs_wrdata ← 書戻しMUX ← reg_out ───┘      │
                                    └──── latched_stalu ───┘
              宛先: decoded_rdをlatched_rdに保持して遅延書込み

  PC経路: reg_pc / reg_next_pc / current_pc / next_pc
  データメモリアドレス: reg_op1 (+ decoded_imm)
  データメモリ書込み値: reg_op2 → mem_la_wdata → mem_wdata</pre>
<p>これは観測に必要な経路を抜粋した概念図であり、ゲート／物理配線図ではない。
とくにload/storeアドレス計算はstmem/ldmem内でreg_op1を更新する処理であり、
今回のmem_wdataが常にalu_outから来るわけではない。</p>
{state_table}
<p>状態値はone-hot形式。上表の件数はP9〜P168の各サンプルにおける状態占有数で、
命令の完了数や普遍的な命令レイテンシではない。</p>
<h3>3.1 PC・デコーダ・書込み先はそれぞれ別の時点を表す</h3>
<ul>
<li><strong>reg_pc:</strong> CPU FSMが取り扱っている命令のPC。先読み命令アドレスとは分離される。</li>
<li><strong>reg_next_pc:</strong> 通常は次の順次PC、JALでは分岐先PCを保持する。</li>
<li><strong>decoded_rd/rs1/rs2:</strong> 最近受理した命令語のビットフィールド。
命令によっては未使用フィールドも数値が出る。</li>
<li><strong>latched_rd:</strong> 今の命令のGPR書込み先を、先読みがdecoded_rdを上書きしても保持する。</li>
<li><strong>latched_store:</strong> 主としてGPR結果保持／書戻しに関係するフラグ。
名前にstoreがあっても、外部メモリのstore要求mem_do_wdataとは別。</li>
<li><strong>latched_stalu:</strong> 書戻しMUXでalu_out_qを選ぶか、reg_outを選ぶか。</li>
<li><strong>latched_branch:</strong> PC変更・リンク値の書戻し経路を選ぶ。JAL時に立つ。</li>
</ul>
<h3>3.2 二つのFSMを同時に読む</h3>
<p>cpu_stateは命令処理の状態、mem_stateはバス処理の状態である。
mem_state=0は開始待ち、1は読出し応答待ち、2は書込み応答待ち、
3は先読みを保持して命令読出し要求を待つ状態。
今回P0〜P168でmem_state=3は観測されていないので、3の説明はRTL定義であってこの波形の遷移実績ではない。</p>
<pre>通常読出し: mem_state 0 → 1 → 0
通常書込み: mem_state 0 → 2 → 0
今回のCOMPRESSED_ISA=0では、バス受理の条件 mem_xfer = mem_valid &amp;&amp; mem_ready</pre>
<p>mem_doneにはmem_do_rinst/rdata/wdata等の条件も入るため、
一般論として「mem_doneとmem_xferは同じ」とは置かない。
mem_la_read/write/addrはlook-ahead経路で、登録されたmem_validより前に要求情報が現れる。
実際の受理はあくまで通常バスのvalid/readyで数える。</p>

<h2 id="boot">4. 起動とaddi x1,x0,1020: C9〜C15</h2>
{charts['fig-boot']}
<ol>
<li><strong>P8:</strong> resetn=0を反映した最終リセットサンプル。
cpu_state=40(fetch)、reg_pc=reg_next_pc=0。GPR全配列のリセットを意味しない。</li>
<li><strong>C9→P9:</strong> resetnを1にした後、fetch処理がmem_do_rinstを1にする。
P9でmem_la_read=1、P10で登録されたmem_valid=1へ進む。</li>
<li><strong>C11:</strong> B11でvalid=ready=1、addr=0、rdata=3fc00093。
P11ではmem_valid=0となり、decoded_rd=1、decoder_trigger=1が保存される。</li>
<li><strong>C12:</strong> triggerを受けて命令開始。reg_next_pc=4、latched_rd=1、
decoded_imm=3fc、cpu_state=20(ld_rs1)。次命令の先読みも準備する。</li>
<li><strong>C13:</strong> x0読出し値0をreg_op1、即値3fcをreg_op2へ保持し、execへ。
組合せALUのalu_out=3fcとなる。</li>
<li><strong>C14:</strong> execが結果を保持してfetchへ戻る。
P14でalu_out_q=3fc、latched_store=1、latched_stalu=1、
cpuregs_write=1、cpuregs_wrdata=3fc。</li>
<li><strong>C15:</strong> 更新前の許可・宛先によりx1へ3fcを書き込む。同じエッジで次のsw命令を開始する。
P15のcpuregs_writeが0に戻っていても、書込みがなかったことにはならない。</li>
</ol>
<p class="key">P14では次のswが既に受理され、decoded_rd=0になっている。
それでもlatched_rd=1を保持するため、C15の結果はx1へ正しく書ける。
decoded_rdだけを見て「addiの結果がx0へ行った」と読んではいけない。</p>

<h2 id="store">5. sw x0,0(x1): 最初のメモリ初期化と先読み</h2>
{charts['fig-memory']}
<p><strong>C15開始 → C16オペランド読出し → C17先読み完了 → C18ストア要求 → C19ストア受理</strong>の順に進む。</p>
<ul>
<li>P16: cpu_state=02(stmem)、reg_pc=04、reg_op1=3fc、reg_op2=0。
dual-portなのでrs1=x1とrs2=x0をld_rs1の1エッジで取得でき、ld_rs2へは遷移しない。</li>
<li>C17: バスは先読みのlw（addr=08、word=0000a103）を受理する。
CPUはまだPC=04のswを実行中。mem_do_wdataを立て、実効アドレスを準備する。
今回は即値0なのでreg_op1は3fcのまま。</li>
<li>P18: mem_state=2、mem_valid=1、mem_instr=0、addr=3fc、strb=f、wdata=0。
先読み命令はinstr_lw=1まで詳細デコードされているが、まだ開始していない。</li>
<li>C19: 4バイト全レーンを有効にして0をメモリへ書き込む。
P19でCPUはfetchへ戻り、decoder_trigger=decoder_pseudo_trigger=1。</li>
</ul>
{charts['fig-bus']}
<p>PRE図のB19とB24ではvalidとreadyが同時に1である。
標準POST波形P19/P24では、応答を処理した後なのでvalid=0、ready=1と見える。</p>
<h3>5.1 pseudo_triggerは「偽の命令」ではない</h3>
<p>lwの命令語はC17で入り、C18で詳細デコード済み。
一方、mem_rdata_qは命令専用レジスタではなく、mem_xferのたびに更新される。
そのためC19のstore応答でmem_rdata_q=0へ上書きされる。
ここで0を新しい命令と再デコードすると、先読みしたlwを失ってしまう。</p>
<pre>詳細デコードを更新するRTL条件:
    decoder_trigger &amp;&amp; !decoder_pseudo_trigger

P19: trigger=1, pseudo=1 → C20で命令開始は許すが、詳細デコードは上書きしない
     mem_rdata_q=0でも、保存済みinstr_lw / decoded_*を使ってlwを開始できる</pre>
<p>CPUがfetchで命令を開始する条件はtriggerを使うが、IRQ無効の今回、pseudoによって開始そのものを禁止しない。
同じtrigger系信号を「命令開始」と「デコード更新」で異なる条件に使い分けている。</p>

<h2 id="load">6. lw x2,0(x1): ロード結果を書戻す経路</h2>
<ol>
<li><strong>C20:</strong> lwを開始。reg_pc=08、reg_next_pc=0c、latched_rd=2。</li>
<li><strong>C21:</strong> reg_op1へx1=3fcを読み、ldmemへ。次のaddi（PC=0c）を先読みする。</li>
<li><strong>C22:</strong> addiの命令語00110113を受理。P22ではCPUがldmemのままmem_do_rdata=1へ。</li>
<li><strong>C23:</strong> 先読みaddiのdecoded_imm=1、instr_addi=1が確定。
同時に実バスは0x3fcからのデータロード要求へ切り替わる。</li>
<li><strong>C24:</strong> B24で0を受け取る。ldmemの処理によりP24.reg_out=0、
latched_store=1、latched_stalu=0。CPUはfetchへ戻る。</li>
<li><strong>C25:</strong> cpuregs_wrdataはreg_out経路から0を選び、x2へ書き込む。
同時に先読み済みaddiを開始する。</li>
</ol>
<p>loadの書戻しは「alu_out_qをそのままx2へ送る」のではない。
<strong>latched_stalu=0 → reg_out → cpuregs_wrdata</strong>というMUX選択が重要である。
ロード後にもpseudo_triggerが立ち、データ値0で先読みaddiを壊さずに再利用する。</p>
<p class="note">P23のdecoded_imm=1は、現在のlwにオフセット1を適用したことを意味しない。
その時点ではlwの実効アドレス3fcはreg_op1へ準備済みであり、
decoded_immは次のaddiの先行デコードを表す。</p>

<h2 id="add">7. addi x2,x2,1とsw x2: 結果選択を値で追う</h2>
{charts['fig-alu']}
<h3>7.1 C25〜C28: x2を0から1へ</h3>
<p>C25でaddiを開始した後、C26でreg_op1=0、reg_op2=1。
P26.alu_add_sub=alu_out=1となり、C27でalu_out_qに1を保持する。
P27ではlatched_store=1、latched_stalu=1なので、C28にx2へ1を書ける。</p>
<pre>書戻し値（通常の結果書込み）:
    cpuregs_wrdata = latched_stalu ? alu_out_q : reg_out

P27: alu_out_q = 00000001
     reg_out  = 0000000d   (= reg_pc 0x0c + decoded_imm 1)
     latched_stalu = 1
     → C28でx2へ書く値は1。0x0dではない。</pre>
<p>exec状態はreg_outへPC+即値も計算するが、addiの最終書戻しでそれを選ぶわけではない。
値の変化だけでなくMUX制御と有効な書込みエッジまで追うと、
「reg_out=0dだから加算器が誤動作」という誤読を避けられる。</p>
<p>P27のdecoded_rdは次のswの0、latched_rdは現在のaddiの2。
初期addiのx1書込みと同じく、宛先保持が先読みとの衝突を防ぐ。</p>
<h3>7.2 C28〜C32: x2=1を外部メモリへ</h3>
<p>C28にswを開始し、C29でreg_op1=3fc、reg_op2=1を読む。
C30では先読みJALのフェッチを完了し、データ書込みへ切り替える。
P31でaddr=3fc、strb=f、wdata=1が保持され、C32で受理される。</p>
<p>書込み先は<strong>x1+S型即値0</strong>、書込みデータは<strong>x2=1</strong>。
32ビット幅、4バイトレーンすべて有効である。
実測の次のstore値2（C48）からも、直前の1がロード・加算されたことを確認できる。</p>

<h2 id="jump">8. jal x0,-12: execへ行かずに後方分岐する</h2>
<ul>
<li><strong>C30:</strong> JAL命令ff5ff06fを先読み受理。
decoded_imm_j=fffffff4（32ビット符号付きで−12）がP30に現れる。</li>
<li><strong>C32:</strong> 直前のswを完了し、保存済みJALを開始できるようpseudo_triggerを発生。</li>
<li><strong>C33:</strong> JALはfetch状態の特別処理で実行される。
P33.reg_pc=14、reg_next_pc=08、latched_branch=1。
PC+4ではなく、0x14+(−12)=0x08を次PCにする。</li>
<li><strong>C34:</strong> reg_pcを08へ更新する。リンク値14+4=18をcpuregs_wrdataに生成するが、
latched_rd=0なので、GPRの書込みは抑止する。</li>
<li><strong>C35:</strong> 分岐先08のlw命令を受理。<strong>C36</strong>にそのlwを開始する。</li>
</ul>
<pre>GPR書込みの実効条件（既定構成）:
    resetn &amp;&amp; cpuregs_write &amp;&amp; (latched_rd != 0)

B34: resetn=1, cpuregs_write=1, cpuregs_wrdata=0x18, latched_rd=0
     → x0への書込みは行わない</pre>
<p class="key">本波形でJALは「ld_rs1→exec」を通らない。
また、cpuregs_write=1が見えても必ずアーキテクチャ上のGPRが更新されるわけではない。
x0の抑止条件まで含めて読む必要がある。</p>
<p>JAL受理時のdecoded_rs1=31やdecoded_rs2=21も、命令語を共通ビット位置で切り出した結果にすぎない。
JALがx31やx21を演算オペランドとして読むことを意味しない。</p>

<h2 id="loop">9. 定常ループ・処理周期・観測終端</h2>
<h3>9.1 定常ループは4命令・16 tick</h3>
<p>最初の増分storeはC32、以後C48、64、80、96、112、128、144、160。
連続した増分storeの間隔は8区間すべて16 tickである。
初期化storeのC19→C32だけは13 tickであり、初期化命令と定常ループを混ぜて平均しない。</p>
<p>例えば2回目のlwはC36開始、C40でデータ1を受理、C41でx2へ1を書きつつaddiを開始。
C44でx2へ2を書きつつswを開始し、C48に2をstore、C49でJALを処理、C52で次のlwを開始する。</p>
<p>1ループは4命令フェッチ＋1データload＋1データstoreの6転送。
今回の設定・TBの範囲では4命令／16 tickなので開始間隔ベースの平均は4 tick/命令だが、
すべての命令が4 tickかかるという意味でも、PicoRV32全体の一般的なCPIでもない。
wait0は追加待ちを挿入しない設定であり、CPU内部の要求準備サイクルまで消えるわけではない。</p>
<h3>9.2 フェッチ40件と開始39件の差</h3>
<p>count_instrはRTLではfetch内のdecoder_triggerによる<strong>命令開始</strong>で増える。
最終P168.count_instr=39だが、40件目の命令フェッチ（C166のPC=0cのaddi）は先読みであり、
まだ開始されていない。従って「40件fetchした＝40命令を完了した」とは主張できない。</p>
<h3>9.3 C168の先まで推測で描かない</h3>
{final_cycles}
<p>最後のC168では、メモリから9を受理し、P168.reg_out=9、cpuregs_write=1、latched_rd=2。
これは次エッジにx2へ9を書ける状態だが、C169は波形にない。
ロード結果のGPR書込みがC168に完了したとは書かない。
既にx2の最終有効書込みはC156の9であり、最後のloadも同じ9なので、値だけでは書込み時点を見分けられない。</p>
<p>今回観測したGPRの有効書込みは19回（x1初期化1回、完了したload結果9回、addi結果9回）、
x0宛の抑止されたリンク値生成が9回。cpuregs配列自体はVCD対象外なので、
これらは実測の書込み許可・宛先・データにRTLの有効条件を適用して導出したイベントである。</p>

<h2 id="pitfalls">10. 波形の誤読を防ぐチェックポイント</h2>
{table(["見えている事象", "誤った読み方", "この波形での正しい解釈"], [
    ["P19 valid=0, ready=1", "転送がなかった", "B19で成立し、C19で処理済み。Pnは更新後。"],
    ["P17 CPU=stmem, decoded_rd=2", "store命令がx2へ書く", "次のlwを先読み中。現在命令の宛先はlatched_rd。"],
    ["P23 decoded_imm=1", "lwが非整列アドレス3fdを読む", "次のaddiの即値。lwのアドレスは既に3fc。"],
    ["P27 reg_out=0d", "addi結果が13になった", "latched_stalu=1なのでalu_out_q=1を書き戻す。"],
    ["P33 cpuregs_write=1", "x0が18に変わる", "latched_rd=0により実GPR書込みを抑止。"],
    ["mem_rdata_qに0やデータ値", "不正命令0を実行した", "共用応答レジスタ。pseudo_triggerで保存済みデコードを使う。"],
    ["latched_store=1", "外部メモリへstoreしている", "結果書戻し用フラグ。外部storeはmem_do_wdataとwstrbで判別。"],
    ["instr_lw/addiがCPU状態と不一致", "制御が破綻している", "次命令の先行デコード／保持値の可能性。validな適用時点を追う。"],
    ["読出し時にもmem_wdataが非0", "同時に書いている", "wstrb=0なのでデータは非有効・保持値。"],
    ["P168書込み許可=1", "C168でその値を書いた", "C168で生成され、次のC169で使用予定。"],
])}
<p>2値シミュレータではRTLの'bx由来の値も0等として見える。
用途が無効な区間の0や保持値を有効なデータと解釈しない。
また、ENABLEDでないPCPI/IRQ/TRACEの0は、その機能の動作を検証したことにはならない。</p>

<h2 id="appendix">11. サイクル対応表と全イベント台帳</h2>
<p>初回ループはエッジを省略せず、更新前→更新後とイベントを同じ行に示す。
GPR書込み欄は直前の許可を使うため、行の「後」のcpuregs_writeとは時点が異なる。</p>
{initial_cycles}
<details><summary>全160エッジの対応表 C9〜C168</summary>{all_cycles}</details>
<details><summary>全39件の命令開始台帳（フェッチ時点と分離）</summary>{launch_table}</details>
<details><summary>全28件のGPR書込み許可イベント（うち有効19・x0抑止9）</summary>{write_table}</details>
<details><summary>全60件のバス受理台帳</summary>{transaction_table}</details>
<p>表計算で利用する場合: <a href="wait0_detail_cycles.csv">サイクル対応CSV</a>。
ロード／フェッチで表示されるwdata、storeで表示されるrdataは、当該操作にとって有効なデータとは限らない。</p>

<h2 id="evidence">12. 説明の根拠と検証・再生成</h2>
<p>この資料は既存のwait0波形を読み直して作成したもので、別の刺激での再シミュレーションや、
未知のサイクル値の補完は行っていない。</p>
<ul>
<li>標準VCDを同梱VCDParserで読み、保存JSONから復元した<strong>全169時点×268信号＝{evidence['vcd_json_comparisons']:,}値</strong>と照合した。</li>
<li>保存済み直前サンプルのレジスタ値を直前Pnと照合し、転送60件もvalid/readyから再抽出して台帳と一致させた。</li>
<li>本文中の重要な値・時点・GPR書込み・定常周期など<strong>{len(evidence['claim_checks'])}件</strong>の主張を機械的に検査し、すべて一致した。
結果・入力ハッシュ・導出台帳は<a href="wait0_detail_evidence.json">根拠JSON</a>に保存した。</li>
<li>ソースのRTL SHA-256が元試行と同じであることも確認した。対象Git commitは
<code>ef203c2b0a3fb793280f5114941416c425c5b461</code>。</li>
</ul>
<p>参照RTLは<a href="../../../../third_party/picorv32/picorv32.v">picorv32.v</a>。
主な対応箇所: メモリ受理・アドレス選択 L373〜384、共用応答保持 L430〜434、メモリFSM L567〜636、
一次デコード L866〜890、詳細デコードの抑止条件 L1037、
CPU状態 L1172〜1179、書戻しMUX L1310〜1335、実GPR書込み条件 L1336〜1346、
開始判定 L1400、fetch/JAL L1490〜1580、オペランド読出し L1581〜1755、
exec L1805〜1828、store/load L1854〜1912。</p>
<p>検証はliteシミュレータが出した波形とソースの関係を整合確認したもので、
Icarus/Verilator等による独立したRTL意味論の照合ではない。
全ISA、割込み、乗除算、圧縮命令、他パラメータ構成の正しさは本資料の対象外。</p>
<p>リポジトリルートから資料だけを再生成するコマンド:</p>
<pre>.\rtl_lite_sim\.venv\Scripts\python.exe .\rtl_lite_sim\external_cases\picorv32\flow_trial_20261119\explain_wait0.py</pre>
<p>生成スクリプト: <a href="explain_wait0.py">explain_wait0.py</a>。
波形自体を再生成する元の試行手順は<a href="REPORT.html">分類〜シミュレーションの時系列レポート</a>を参照。
このHTMLは図と説明を内包しており、単体で共有できる。リンク先の原データを照合する場合だけ関連ファイルが必要。</p>
</html>"""
    (HERE / "WAVEFORM_DETAIL_WAIT0.html").write_text(
        finish_document(report, "WAVEFORM_DETAIL_WAIT0.html"), encoding="utf-8")


if __name__ == "__main__":
    main()
