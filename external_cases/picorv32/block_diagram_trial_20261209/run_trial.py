"""PicoRV32 / PicoSoC 第一階層ブロック図の作図可否検討 — 試行スクリプト。

rtl_lite_sim の venv で実行する（経路A・作図）。経路B（pyslang）は別 venv の python を
--pyslang-python で渡した場合のみ実行し、無ければスキップして記録に残す。
経路A の構造抽出（rtlsim.structure）と作図（rtlsim.blockdiag）は rtl_lite_sim 本体のモジュールを使う
（第4ラウンドで本フォルダの frontend_rtlsim.py / blockdiag.py を本体へ移した）。

    rtl_lite_sim/.venv/Scripts/python.exe run_trial.py --pyslang-python <venv>/Scripts/python.exe
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

OUT = Path(__file__).resolve().parent
PROJECT = OUT.parents[2]
ROOT = PROJECT.parent
RESULTS = OUT / "results"
FIGURES = OUT / "figures"

import lark  # noqa: E402
from rtlsim import Simulator  # noqa: E402
from rtlsim import blockdiag  # noqa: E402
from rtlsim import parser as rp  # noqa: E402
from rtlsim import structure as fr  # noqa: E402

SOC_FILES = ["third_party/picorv32/picosoc/picosoc.v", "third_party/picorv32/picorv32.v",
             "third_party/picorv32/picosoc/spimemio.v", "third_party/picorv32/picosoc/simpleuart.v"]
CORE_FILE = "third_party/picorv32/picorv32.v"
TIMELINE: list[dict] = []


def scrub(value):
    if isinstance(value, str):
        for root in (str(ROOT), ROOT.as_posix()):
            value = value.replace(root, "<workspace>")
        return value
    if isinstance(value, dict):
        return {k: scrub(v) for k, v in value.items()}
    if isinstance(value, list):
        return [scrub(v) for v in value]
    return value


def stamp(step: str, title: str, status: str, started: float, **details) -> None:
    TIMELINE.append({"step": step, "title": title, "status": status,
                     "time": datetime.now().isoformat(timespec="seconds"),
                     "seconds": round(time.perf_counter() - started, 3), **scrub(details)})
    print(f"[{TIMELINE[-1]['time']}] {step} {status}: {title}")


def dump(name: str, data) -> None:
    (RESULTS / name).write_text(json.dumps(scrub(data), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git(*args: str) -> str:
    done = subprocess.run(["git", *args], capture_output=True, text=True, encoding="utf-8")
    return done.stdout.strip()


# ---------------------------------------------------------------- 作図設定（手動注記はここに集約）

SECTION_GLOSS = {"Internal PCPI Cores": "内部PCPIコア応答の選択", "Memory Interface": "メモリインタフェース",
                 "Instruction Decoder": "命令デコーダ", "Main State Machine": "メインステートマシン"}
NOTE_GLOBAL = "clk / resetn は全ブロックへ分配されるため図から省略。"


def soc_config(scope: dict) -> dict:
    cpu = next(i for i in scope["instances"] if i["name"] == "cpu")
    mem = next(i for i in scope["instances"] if i["name"] == "memory")
    words = mem["params"].get("WORDS")
    shown = ("COMPRESSED_ISA", "ENABLE_MUL", "ENABLE_DIV", "ENABLE_IRQ")
    return {
        "mode": "instances+glue",
        "title": "PicoSoC 第一階層ブロック図（RTL から自動生成 / module picosoc 直下）",
        "boundary_label": "module picosoc（third_party/picorv32/picosoc/picosoc.v）",
        "header_notes": [NOTE_GLOBAL,
                         "ブロック = インスタンス / グルー論理（文の読み書き関係で自動クラスタ化）/ 外部ポート群。"
                         "ブロック名の日本語は人手注記、それ以外は RTL から抽出。"],
        "port_groups": [
            {"key": "irq", "label": "外部割込み", "prefixes": ["irq_"]},
            {"key": "iomem", "label": "iomem ユーザ回路I/F", "prefixes": ["iomem_"]},
            {"key": "flash", "label": "SPI Flash 端子", "prefixes": ["flash_"]},
            {"key": "ser", "label": "シリアル端子", "prefixes": ["ser_"]},
        ],
        "instance_titles": {"cpu": "PicoRV32 CPU", "spimemio": "XIP SPI Flash コントローラ", "simpleuart": "UART",
                            "memory": "オンチップ SRAM"},
        "instance_extra": {
            "cpu": [", ".join(f"{k}={cpu['params'][k]}" for k in shown if k in cpu["params"])],
            "memory": [f"WORDS={words}（{words}×32bit = {words * 4} B）"] if words else [],
        },
        "cluster_titles": {"mem_ready": "システムバス制御", "irq": "IRQ ベクタ組立"},
        "cluster_gloss": {"mem_ready": "アドレスデコード・ready/rdata 選択", "irq": "irq[31:0] の組立"},
        "order_hint": ["in:irq", "in:iomem", "in:flash", "in:ser", "kind:glue", "inst:cpu", "inst:spimemio",
                       "inst:simpleuart", "inst:memory", "out:iomem", "out:flash", "out:ser"],
    }


def core_config(title: str, boundary: str, extra_note: str) -> dict:
    sections = blockdiag.detect_sections(read(CORE_FILE), "picorv32")
    return {
        "mode": "sections",
        "title": title,
        "boundary_label": boundary,
        "header_notes": [NOTE_GLOBAL,
                         "ブロック = ソース中の節見出しコメント（// Memory Interface 等）で区切った文の集まり + "
                         "接頭辞規則（alu_*, cpuregs*）+ インスタンス + 外部ポート群。",
                         extra_note],
        "section_file": CORE_FILE,
        "sections": [(line, name, SECTION_GLOSS.get(name, "")) for line, name in sections],
        "prefix_rules": [
            {"key": "alu", "title": "ALU", "gloss": "alu_* を書く文", "prefixes": ["alu_"]},
            {"key": "regif", "title": "Register File I/F", "gloss": "cpuregs* を書く文", "prefixes": ["cpuregs"]},
        ],
        "header_title": "冒頭部（最初の節見出しより前）",
        "port_groups": [
            {"key": "mem_la", "label": "先読みメモリI/F", "prefixes": ["mem_la_"]},
            {"key": "mem", "label": "メモリI/F", "prefixes": ["mem_"]},
            {"key": "pcpi", "label": "PCPI", "prefixes": ["pcpi_"]},
            {"key": "irq", "label": "割込み", "prefixes": ["irq", "eoi"]},
            {"key": "trace", "label": "トレース", "prefixes": ["trace_"]},
            {"key": "trap", "label": "トラップ", "prefixes": ["trap"]},
        ],
        "instance_titles": {"pcpi_mul": "乗算器（PCPI）", "pcpi_div": "除算器（PCPI）", "cpuregs": "レジスタファイル"},
        "order_hint": ["in:mem", "in:pcpi", "in:irq", "sec:Memory Interface", "sec:Instruction Decoder",
                       "rule:regif", "inst:cpuregs", "rule:alu", "sec:Main State Machine", "sec:header",
                       "inst:pcpi_mul", "inst:pcpi_div", "sec:Internal PCPI Cores"],
        "legend_max_items": 12,
    }


# ---------------------------------------------------------------- 突き合わせ

def compare_scopes(a: dict, b: dict) -> dict:
    diff: dict = {"statements_only_A": [], "statements_only_B": [], "statement_field_diffs": [],
                  "instances_only_A": [], "instances_only_B": [], "instance_diffs": [], "port_diffs": [],
                  "module_ports_equal": None}
    sa = {s["id"]: s for s in a["statements"]}
    sb = {s["id"]: s for s in b["statements"]}
    diff["statements_only_A"] = sorted(set(sa) - set(sb))
    diff["statements_only_B"] = sorted(set(sb) - set(sa))
    for key in sorted(set(sa) & set(sb)):
        for field in ("kind", "reads", "writes"):
            if sa[key][field] != sb[key][field]:
                diff["statement_field_diffs"].append({"id": key, "field": field, "A": sa[key][field],
                                                      "B": sb[key][field]})
    ia = {i["name"]: i for i in a["instances"]}
    ib = {i["name"]: i for i in b["instances"]}
    diff["instances_only_A"] = sorted(set(ia) - set(ib))
    diff["instances_only_B"] = sorted(set(ib) - set(ia))
    for name in sorted(set(ia) & set(ib)):
        for field in ("module", "file", "line", "params"):
            if ia[name][field] != ib[name][field]:
                diff["instance_diffs"].append({"instance": name, "field": field, "A": ia[name][field],
                                               "B": ib[name][field]})
        pa = {p["port"]: p for p in ia[name]["ports"]}
        pb = {p["port"]: p for p in ib[name]["ports"]}
        for port in sorted(set(pa) | set(pb)):
            for field in ("dir", "width", "class", "reads", "writes"):
                va = pa.get(port, {}).get(field)
                vb = pb.get(port, {}).get(field)
                if va != vb:
                    diff["port_diffs"].append({"instance": name, "port": port, "field": field, "A": va, "B": vb})
    diff["module_ports_equal"] = a["ports"] == b["ports"]
    diff["counts"] = {"statements": [len(sa), len(sb)], "instances": [len(ia), len(ib)]}
    diff["identical"] = not any(v for k, v in diff.items() if isinstance(v, list)) and diff["module_ports_equal"]
    return diff


def edge_key(graph: dict) -> set:
    title = {b["id"]: b["title"] for b in graph["blocks"]}
    return {(title[e["src"]], title[e["dst"]], tuple(e["signals"])) for e in graph["edges"]}


# ---------------------------------------------------------------- Markdown 表（REPORT.md へ転記する素材）

def md_tables(name: str, graph: dict) -> str:
    title = {b["id"]: b["title"] for b in graph["blocks"]}
    lines = [f"### {name}", "", "| ブロック | 種別 | 根拠（ファイル:行） | 文/ポート数 |", "|---|---|---|---|"]
    kinds = {"instance": "インスタンス", "glue": "グルー論理", "section": "節/規則", "port_in": "入力ポート群",
             "port_out": "出力ポート群"}
    for block in graph["blocks"]:
        evidence = block.get("evidence") or ", ".join(block["sub"])
        lines.append(f"| {block['title']} | {kinds[block['kind']]} | {evidence} | {len(block['members'])} |")
    lines += ["", "| # | 接続（書く側 → 読む側） | bit | 信号 | 書く側の根拠 | 読む側の根拠 |", "|---|---|---|---|---|---|"]
    for edge in sorted(graph["edges"], key=lambda e: e["no"]):
        sigs = ", ".join(blockdiag.compress_names([blockdiag.display_signal(s) for s in edge["signals"]], 16))
        src_ev = ", ".join(blockdiag.short_id(s) for s in edge["src_evidence"][:6])
        dst_ev = ", ".join(blockdiag.short_id(s) for s in edge["dst_evidence"][:6])
        if len(edge["src_evidence"]) > 6:
            src_ev += f" …他{len(edge['src_evidence']) - 6}"
        if len(edge["dst_evidence"]) > 6:
            dst_ev += f" …他{len(edge['dst_evidence']) - 6}"
        arrow = "→" if edge["direction"] == "forward" else "→（戻り）"
        lines.append(f"| {edge['no']} | {title[edge['src']]} {arrow} {title[edge['dst']]} | {edge['bits']} | {sigs} | "
                     f"{src_ev} | {dst_ev} |")
    notes = graph["notes"]
    lines += ["", f"- 書込み無しで除外した文: {', '.join(map(blockdiag.short_id, notes['dropped_no_write'])) or 'なし'}",
              f"- 誰にも読まれない値のみを作る文（デバッグ用など）として除外: "
              f"{', '.join(blockdiag.short_id(d['id']) for d in notes['dropped_dead']) or 'なし'}",
              f"- 書かれるが読まれない信号: {', '.join(notes['unused_signals']) or 'なし'}",
              f"- 読まれるが駆動元の無い信号: {', '.join(notes['undriven_signals']) or 'なし'}",
              f"- 未接続のインスタンスポート: "
              + ("; ".join(f"{u['instance']}: {', '.join(blockdiag.compress_names(u['ports'], 12))}"
                           for u in notes["unconnected_instance_ports"]) or "なし"),
              f"- 接続が無く図から外したブロック: {', '.join(notes['isolated_blocks']) or 'なし'}", ""]
    return "\n".join(lines)


# ---------------------------------------------------------------- 本体

def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pyslang-python", default=None)
    args = ap.parse_args()
    RESULTS.mkdir(exist_ok=True)
    FIGURES.mkdir(exist_ok=True)

    # T0 環境
    t = time.perf_counter()
    tools = {name: (shutil.which(name) is not None) for name in ("yosys", "iverilog", "verilator", "dot", "netlistsvg")}
    stamp("T0", "環境確認（外部EDA/作図ツールの有無）", "OK", t, python=platform.python_version(), lark=lark.__version__,
          tools_in_path=tools, pyslang_python=bool(args.pyslang_python))

    # T1 rtl_lite_sim をそのまま使う（第1ラウンドの結果 results/round1/ と比較）
    before = {c["case"]: c for c in json.loads((RESULTS / "round1" / "t1_rtlsim_asis.json").read_text(encoding="utf-8"))}
    t1_results = []
    cases = [("picorv32.v 単体", [CORE_FILE]), ("simpleuart.v 単体", ["third_party/picorv32/picosoc/simpleuart.v"]),
             ("spimemio.v 単体", ["third_party/picorv32/picosoc/spimemio.v"]),
             ("picosoc.v 単体", ["third_party/picorv32/picosoc/picosoc.v"]), ("picosoc 一式（4ファイル連結）", SOC_FILES)]
    for label, files in cases:
        t = time.perf_counter()
        sources = fr.SourceSet([(f, read(f)) for f in files])
        was = before.get(label, {})
        round1 = "OK" if was.get("ok") else f"NG {was.get('where')}"
        try:
            modules = rp.parse_source("\n".join(sources.lines) + "\n")
            info = {"case": label, "ok": True, "round1": round1, "modules": {
                name: {"ports": len(m.ports), "instances": [(i.instance_name, i.module_name) for i in m.instances]}
                for name, m in modules.items()}}
            stamp("T1", f"rtl_lite_sim.parse_source: {label}", "OK", t, round1=round1, modules=list(modules))
        except Exception as exc:  # noqa: BLE001 - 失敗内容そのものが試行結果
            line = getattr(exc, "line", None)
            where = "%s:%s" % sources.locate(line) if line else "?"
            message = str(exc).splitlines()[0]
            info = {"case": label, "ok": False, "round1": round1, "error": f"{type(exc).__name__}: {message}",
                    "where": where,
                    "source_line": read(where.rsplit(":", 1)[0]).splitlines()[int(where.rsplit(":", 1)[1]) - 1].strip()
                    if line else None}
            stamp("T1", f"rtl_lite_sim.parse_source: {label}", "NG", t, round1=round1, error=info["error"], where=where)
        t1_results.append(info)
    t = time.perf_counter()
    sim = Simulator()
    sim.load("\n".join(read(f) for f in SOC_FILES), top="picosoc")
    sim.set("resetn", 0)
    sim.tick(3)
    sim.set("resetn", 1)
    sim.tick(2)
    elab = {"case": "Simulator.load(top=picosoc) + リセット解除2サイクル", "ok": True,
            "signals": len(sim.signal_info()),
            "memories": {k: v["depth"] for k, v in sim.signal_info().items() if v["kind"] == "memory"},
            "mem_valid": sim.get("mem_valid"), "mem_addr": f"0x{sim.get('mem_addr'):08x}"}
    t1_results.append(elab)
    stamp("T1", "rtl_lite_sim.Simulator.load: picosoc 一式を階層フラット化して実行", "OK", t,
          **{k: v for k, v in elab.items() if k not in ("case", "ok")})
    dump("t1_rtlsim_asis.json", t1_results)

    # T2 経路A: rtl_lite_sim の前処理・文法・Transformer（前処理シムなし）
    t = time.perf_counter()
    soc_sources = fr.SourceSet([(f, read(f)) for f in SOC_FILES])
    soc = fr.parse_sources(soc_sources)
    if not soc["ok"]:
        stamp("T2", "経路A: picosoc 一式を解析（前処理シムなし）", "NG", t, error=soc["error"], where=soc["where"])
        raise SystemExit(1)
    route_a = {"picosoc": fr.extract_scope(soc, soc_sources, "picosoc", "picosoc")}
    stamp("T2", "経路A: picosoc 一式を解析（前処理シムなし）", "OK", t, modules=sorted(soc["modules"]))
    t = time.perf_counter()
    overrides = next(i for i in soc["modules"]["picosoc"].instances if i.instance_name == "cpu").param_overrides
    route_a["picosoc.cpu"] = fr.extract_scope(soc, soc_sources, "picorv32", "picosoc.cpu", overrides)
    stamp("T2", "経路A: picosoc.cpu（cpu の #(...) を Module.specialize で反映）", "OK", t,
          instances=[i["name"] for i in route_a["picosoc.cpu"]["instances"]])
    t = time.perf_counter()
    core_sources = fr.SourceSet([(CORE_FILE, read(CORE_FILE))])
    core = fr.parse_sources(core_sources)
    route_a["picorv32"] = fr.extract_scope(core, core_sources, "picorv32", "picorv32")
    stamp("T2", "経路A: picorv32 単体（既定パラメータ）", "OK", t,
          instances=[i["name"] for i in route_a["picorv32"]["instances"]])
    dump("routeA_scopes.json", {"preprocess_shims": "なし（第1ラウンドで使った S1〜S4 の記録は round1/routeA_shim_logs.json）",
                                "scopes": route_a})

    # T3 経路B: pyslang
    route_b = None
    t = time.perf_counter()
    if args.pyslang_python:
        done = subprocess.run([args.pyslang_python, str(OUT / "frontend_pyslang.py"), "--root", str(ROOT),
                               "--out", str(RESULTS / "routeB_scopes.json")], capture_output=True, text=True,
                              encoding="utf-8")
        if done.returncode == 0:
            payload = json.loads((RESULTS / "routeB_scopes.json").read_text(encoding="utf-8"))
            dump("routeB_scopes.json", payload)
            route_b = payload["scopes"]
            stamp("T3", "経路B: pyslang でエラボレーション・抽出", "OK", t, pyslang=payload["tool"]["pyslang"],
                  compilations=[{k: c[k] for k in ("top", "diagnostics", "errors", "blocking_errors", "codes")}
                                for c in payload["compilations"]], hierarchy=payload["hierarchy"])
        else:
            stamp("T3", "経路B: pyslang でエラボレーション・抽出", "NG", t, stderr=done.stderr[-2000:])
    else:
        stamp("T3", "経路B: pyslang でエラボレーション・抽出", "SKIP", t, reason="--pyslang-python 未指定")

    # T4 突き合わせ（抽出結果）
    t = time.perf_counter()
    crosscheck = {}
    if route_b:
        crosscheck = {name: compare_scopes(route_a[name], route_b[name]) for name in route_a}
        status = "OK" if all(c["identical"] for c in crosscheck.values()) else "DIFF"
        stamp("T4", "経路A と経路B の抽出結果を突き合わせ", status, t,
              identical={k: v["identical"] for k, v in crosscheck.items()},
              counts={k: v["counts"] for k, v in crosscheck.items()})
    else:
        stamp("T4", "経路A と経路B の抽出結果を突き合わせ", "SKIP", t)

    # T5/T6 作図
    figures = [
        ("T5", "picosoc_level1", "picosoc", soc_config(route_a["picosoc"])),
        ("T6", "picorv32_core_picosoc_cfg", "picosoc.cpu",
         core_config("PicoRV32 コア内部ブロック図（picosoc の cpu 構成: MUL/DIV 有効・レジスタファイル外付け）",
                     "module picorv32（third_party/picorv32/picorv32.v）— picosoc.cpu として特殊化",
                     "パラメータ: picosoc.v の cpu インスタンスの #(...) を反映。")),
        ("T6", "picorv32_core_default", "picorv32",
         core_config("PicoRV32 コア内部ブロック図（既定パラメータ・単体）",
                     "module picorv32（third_party/picorv32/picorv32.v）— 既定パラメータ",
                     "既定では PCPI 内蔵コア無効・レジスタファイルは内部配列 cpuregs（インスタンス無し）。")),
    ]
    tables = ["# 自動生成: ブロック/エッジ表（run_trial.py）", ""]
    graph_summary = {}
    ortho_stats = {}
    for step, name, scope_name, cfg in figures:
        t = time.perf_counter()
        graph = blockdiag.build_graph(route_a[scope_name], cfg)
        started = time.perf_counter()
        svg, stats = blockdiag.render_svg(graph, cfg, style="ortho")
        ortho_stats[name] = {**stats, "render_seconds": round(time.perf_counter() - started, 3)}
        (FIGURES / f"{name}.svg").write_text(svg, encoding="utf-8")
        same_as_b = None
        if route_b:
            graph_b = blockdiag.build_graph(route_b[scope_name], cfg)
            same_as_b = edge_key(graph) == edge_key(graph_b) and \
                {b["title"] for b in graph["blocks"]} == {b["title"] for b in graph_b["blocks"]}
        dump(f"graph_{name}.json", {"stats": stats, "edges_identical_to_routeB": same_as_b, **graph})
        tables.append(md_tables(f"{name}（{scope_name}）", graph))
        graph_summary[name] = {**{k: v for k, v in stats.items() if k not in ("layer_of", "ortho")},
                               "ortho_trials": stats["ortho"]["trials"], "edges_identical_to_routeB": same_as_b}
        stamp(step, f"作図: figures/{name}.svg（直交配線）", "OK", t, **graph_summary[name])
    (RESULTS / "tables.md").write_text("\n".join(tables), encoding="utf-8")
    if crosscheck:
        dump("crosscheck.json", crosscheck)

    # T7 直交化の後処理の効果: 後処理前（曲線）の図を figures/curved/ に出し、経路の計測値を比べる
    t = time.perf_counter()
    curved_dir = FIGURES / "curved"
    curved_dir.mkdir(exist_ok=True)
    metrics = {}
    for _, name, scope_name, cfg in figures:
        graph = blockdiag.build_graph(route_a[scope_name], cfg)
        started = time.perf_counter()
        svg, curved = blockdiag.render_svg(graph, cfg, style="curved")
        curved_seconds = time.perf_counter() - started
        (curved_dir / f"{name}.svg").write_text(svg, encoding="utf-8")
        ortho = ortho_stats[name]
        metrics[name] = {
            "curved": {"figure": f"figures/curved/{name}.svg", "width": curved["width"], "height": curved["height"],
                       "render_seconds": round(curved_seconds, 3), **curved["route"]},
            "ortho": {"figure": f"figures/{name}.svg", "width": ortho["width"], "height": ortho["height"],
                      "render_seconds": ortho["render_seconds"], **ortho["route"],
                      "trials": ortho["ortho"]["trials"], "tracks": ortho["ortho"]["tracks"]},
            "ortho_bends_by_edge": ortho["ortho"]["bends_by_edge"],
        }
    dump("ortho_metrics.json", {"params": {k: getattr(blockdiag, k) for k in dir(blockdiag) if k.startswith("ORTHO_")},
                                "figures": metrics})
    stamp("T7", "直交化の後処理の効果（後処理前の曲線版 figures/curved/ と比較）", "OK", t,
          **{name: {key: f"{m['curved'][key]} → {m['ortho'][key]}" for key in (
              "bends_total", "bends_max", "straight_edges", "edges_over_2_bends", "edge_crossings",
              "line_overlaps", "edges_through_blocks", "height")} for name, m in metrics.items()})

    # T8 rtl_lite_sim 本体の CLI（rtlsim diagram）で T5/T6 の図を再現: 作図設定を JSON に書き出して CLI に渡し、
    #    出力 SVG が figures/*.svg とバイト単位で一致するかを確かめる
    t = time.perf_counter()
    cli_dir = RESULTS / "cli"
    cli_dir.mkdir(exist_ok=True)
    cli_inputs = {"picosoc": (SOC_FILES, "picosoc", {}), "picosoc.cpu": (SOC_FILES, "picorv32", overrides),
                  "picorv32": ([CORE_FILE], "picorv32", {})}
    reproduced = {}
    with tempfile.TemporaryDirectory() as tmp:
        for _, name, scope_name, cfg in figures:
            config = cli_dir / f"{name}.json"
            config.write_text(json.dumps(cfg, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
            files, top, params = cli_inputs[scope_name]
            args = ["diagram", *files, "--top", top, *(f"--param={k}={v}" for k, v in params.items()),
                    "--config", config.relative_to(ROOT).as_posix()]
            done = subprocess.run(
                [sys.executable, "-m", "rtlsim", *args, "--out", str(Path(tmp) / f"{name}.svg")],
                cwd=ROOT, capture_output=True, encoding="utf-8",
                env=dict(os.environ, PYTHONPATH=str(PROJECT / "src"), PYTHONIOENCODING="utf-8"),
            )
            produced = Path(tmp) / f"{name}.svg"
            reproduced[name] = {
                "command": " ".join(["python -m rtlsim", *args, "--out", f"{name}.svg"]),
                "returncode": done.returncode,
                "identical_to_figure": produced.exists() and produced.read_bytes() == (FIGURES / f"{name}.svg").read_bytes(),
                "stdout": [line for line in done.stdout.splitlines() if not line.startswith("diagram written")],
                "stderr": done.stderr[-2000:],
            }
    dump("cli_reproduce.json", reproduced)
    stamp("T8", "rtlsim diagram（本体 CLI）で T5/T6 の図を再現し figures/*.svg と比較",
          "OK" if all(r["identical_to_figure"] for r in reproduced.values()) else "DIFF", t,
          identical={name: r["identical_to_figure"] for name, r in reproduced.items()})

    dump("trial_log.json", TIMELINE)
    scripts = ["run_trial.py", "frontend_pyslang.py"]
    rtlsim_src = PROJECT / "src" / "rtlsim"
    provenance = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "rtl_commit": git("-C", str(ROOT / "third_party" / "picorv32"), "rev-parse", "HEAD"),
        "rtl_dirty": git("-C", str(ROOT / "third_party" / "picorv32"), "status", "--porcelain"),
        "workspace_commit": git("-C", str(ROOT), "rev-parse", "HEAD"),
        "rtl_sha256": {f: sha256(ROOT / f) for f in SOC_FILES},
        "rtl_lite_sim_sha256": {name: sha256(rtlsim_src / name) for name in (
            "parser.py", "grammar.lark", "ast_nodes.py", "literals.py", "elaborate.py", "evaluator.py", "api.py",
            "structure.py", "blockdiag.py", "__main__.py")},
        "script_sha256": {s: sha256(OUT / s) for s in scripts},
        "ortho_params": {k: getattr(blockdiag, k) for k in dir(blockdiag) if k.startswith("ORTHO_")},
        "python": sys.version,
        "lark": lark.__version__,
        "pyslang": (json.loads((RESULTS / "routeB_scopes.json").read_text(encoding="utf-8"))["tool"]["pyslang"]
                    if route_b else None),
        "figures": graph_summary,
    }
    (OUT / "provenance.json").write_text(json.dumps(scrub(provenance), ensure_ascii=False, indent=2) + "\n",
                                         encoding="utf-8")


if __name__ == "__main__":
    main()
