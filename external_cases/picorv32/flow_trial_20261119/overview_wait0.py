"""Generate a CPU overview using only directly declared picorv32 TOP signals."""
from __future__ import annotations

from datetime import datetime
from html import escape
import json

from explain_wait0 import HERE, ROOT, load_json, sha, table, waveform
from rtlsim.parser import parse_source
from waveform_viewer.parser.vcd_parser import VCDParser
from wavedrom_support import finish_document, save_chart, signal_tokens

SELECTED = [
    "resetn", "trap", "cpu_state", "reg_pc", "reg_next_pc",
    "mem_valid", "mem_ready", "mem_instr", "mem_addr", "mem_wstrb", "mem_wdata", "mem_rdata",
]
STATE_LABELS = {64: "F", 32: "R", 8: "E", 2: "S", 1: "L"}


def overview_timeline(post: dict[int, dict], transfers: list[dict], start: int, end: int) -> str:
    events = {event["cycle"]: event for event in transfers}
    signals = [
        signal_tokens("cpu_state (Pn)", [STATE_LABELS[post[c]["cpu_state"]] for c in range(start, end + 1)]),
        signal_tokens("reg_pc (Pn)", [f'{post[c]["reg_pc"]:02x}' for c in range(start, end + 1)]),
    ]
    for kind, name, field in (
        ("ifetch", "IF addr (Cn)", "addr"), ("load", "LOAD value (Cn)", "rdata"),
        ("store", "STORE value (Cn)", "wdata"),
    ):
        values = [
            f'{events[c][field]:02x}' if c in events and events[c]["type"] == kind else "-"
            for c in range(start, end + 1)
        ]
        signals.append(signal_tokens(name, values))
    return save_chart(f"overview-top-{start}-{end}", {
        "signal": [["POST states", *signals[:2]], ["Accepted Cn events", *signals[2:]]],
        "head": {"text": "CPU TOP overview", "tick": start},
        "foot": {"text": "Pn = POST; Cn = accepted edge; '-' = no event; HEX data"},
        "config": {"hscale": 1},
    })


def store_trend(stores: list[dict]) -> str:
    return save_chart("overview-counter-events", {
        "signal": [
            signal_tokens("actual edge", [f'C{event["cycle"]}' for event in stores]),
            signal_tokens("store value (decimal)", [str(event["wdata"]) for event in stores]),
            signal_tokens("address (HEX)", [f'{event["addr"]:x}' for event in stores]),
        ],
        "head": {"text": "Accepted STORE event sequence", "tick": 0},
        "foot": {"text": "Event index only: actual Cn intervals are NON-UNIFORM"},
        "config": {"hscale": 2},
    })


def main() -> None:
    rtl = ROOT / "third_party" / "picorv32" / "picorv32.v"
    if sha(rtl) != load_json("provenance.json")["rtl_sha256"]:
        raise ValueError("RTL differs from the original experiment")
    module = parse_source(rtl.read_text(encoding="utf-8"))["picorv32"]
    ports = {port.name: port.direction for port in module.ports}
    directly_declared = set(ports) | {name for net in module.nets for name in net.names}
    if not set(SELECTED) <= directly_declared or any("." in name for name in SELECTED):
        raise ValueError("Overview includes signals outside the first hierarchy of picorv32")
    parsed = VCDParser().parse_file(HERE / "wait0.vcd")
    signals = {signal.name: signal for signal in parsed.signals}
    post = {
        c: {name: int(signals[name].get_value_at(c), 2) for name in SELECTED}
        for c in range(169)
    }
    changes = {row["cycle"]: row["changes"] for row in load_json("wait0_waveform.json")}
    current: dict[str, int] = {}
    for c in range(169):
        current.update(changes.get(c, {}))
        if post[c] != {name: current[name] for name in SELECTED}:
            raise ValueError(f"VCD/JSON mismatch at P{c}")
    pre = {row["cycle"]: {name: row[name] for name in SELECTED}
           for row in load_json("wait0_pre_edge.json")}
    transfers = load_json("wait0_transactions.json")
    accepted = {c for c, row in pre.items() if row["mem_valid"] and row["mem_ready"]}
    if accepted != {event["cycle"] for event in transfers}:
        raise ValueError("Acceptance cycles disagree with TOP memory interface")
    for event in transfers:
        row = pre[event["cycle"]]
        kind = "ifetch" if row["mem_instr"] else "store" if row["mem_wstrb"] else "load"
        expected = {
            "type": kind, "addr": row["mem_addr"], "rdata": row["mem_rdata"],
            "wdata": row["mem_wdata"], "wstrb": row["mem_wstrb"],
        }
        if any(event[key] != value for key, value in expected.items()):
            raise ValueError("Transfer contents disagree with TOP memory interface")
    stores = [event for event in transfers if event["type"] == "store"]
    loads = [event for event in transfers if event["type"] == "load"]
    claims = {
        "reset_through_P8": all(post[c]["resetn"] == 0 for c in range(9)),
        "reset_released_P9": post[9]["resetn"] == 1,
        "store_values": [event["wdata"] for event in stores] == list(range(10)),
        "store_address_mask": all(event["addr"] == 1020 and event["wstrb"] == 15 for event in stores),
        "load_values": [event["rdata"] for event in loads] == list(range(10)),
        "first_store_C19": stores[0]["cycle"] == 19,
        "first_load_C24": loads[0]["cycle"] == 24,
        "increment_store_C32": stores[1]["cycle"] == 32,
        "add_state_P26": post[26]["cpu_state"] == 8,
        "jump_P33": post[33]["reg_pc"] == 20 and post[33]["reg_next_pc"] == 8,
        "target_P34": post[34]["reg_pc"] == 8,
        "target_fetch_C35": any(e["cycle"] == 35 and e["type"] == "ifetch" and e["addr"] == 8 for e in transfers),
        "steady_period_16": all(b["cycle"] - a["cycle"] == 16 for a, b in zip(stores[1:], stores[2:])),
        "last_store_C160": stores[-1]["cycle"] == 160 and stores[-1]["wdata"] == 9,
        "last_load_C168": loads[-1]["cycle"] == 168 and loads[-1]["rdata"] == 9,
        "trap_always_zero": all(row["trap"] == 0 for row in post.values()),
    }
    if not all(claims.values()):
        raise ValueError("Overview claim failed: " + json.dumps(claims))
    proof = {
        "generated_at": datetime.now().astimezone().isoformat(),
        "scope": "picorv32 ports plus directly declared PC/state signals; no child hierarchy",
        "signals": [{"name": name, "scope": ports.get(name, "TOP internal"),
                     "width": signals[name].width} for name in SELECTED],
        "vcd_sha256": sha(HERE / "wait0.vcd"), "rtl_sha256": sha(rtl),
        "vcd_json_comparisons": 169 * len(SELECTED), "claims": claims,
    }
    (HERE / "wait0_top_overview_evidence.json").write_text(
        json.dumps(proof, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    timeline = overview_timeline(post, transfers, 8, 21) + overview_timeline(post, transfers, 22, 36)
    bus = waveform(
        "TOP memory interface: first STORE and LOAD", "PRE", pre, 17, 25,
        ["mem_valid", "mem_ready", "mem_instr", "mem_addr", "mem_wstrb", "mem_wdata", "mem_rdata"],
        {"mem_valid", "mem_ready", "mem_instr"}, accepted,
    )
    trend = store_trend(stores)
    signal_table = table(
        ["見たいこと", "TOP直下で見る信号", "読み方"],
        [
            ["起動・異常", "resetn / trap", "resetn=0でリセット。trapは観測中ずっと0。"],
            ["CPUがどこを実行中か", "reg_pc / reg_next_pc", "現在扱う命令PCと次PC。分岐で次PCが戻る。"],
            ["CPUが何をしているか", "cpu_state", "F:命令開始待ち/境界、R:レジスタ読出し、E:演算、L:load、S:store。"],
            ["転送が成立したか", "mem_valid / mem_ready", "エッジ直前に両方1なら受理。"],
            ["命令かデータか", "mem_instr / mem_wstrb", "命令読出し、データ読出し、データ書込みを区別。"],
            ["アクセス先と値", "mem_addr / mem_rdata / mem_wdata", "0x3fcの読出し値と書込み値を追う。"],
        ],
    )
    stages = table(
        ["区間/エッジ", "TOP信号で見えること", "CPU動作の概略"],
        [
            ["C1〜8", "resetn=0、reg_pc=0、メモリ転送なし", "起動前のリセット"],
            ["C11〜15", "PC=00の命令フェッチ、F→R→E→F、PCが04へ", "データ領域を使うための準備"],
            ["C19", "データwrite: addr=3fc、mask=f、wdata=0", "カウンタを0に初期化"],
            ["C24", "データread: addr=3fc、rdata=0", "現在のカウンタ値を読む"],
            ["C25〜28", "PC=0c、R→E→F。P26でEを観測", "既知プログラムの加算区間"],
            ["C32", "データwrite: addr=3fc、wdata=1", "1増えた値を書き戻す"],
            ["C33〜36", "次PC=08、PCも08へ戻り、C35に08を再フェッチ", "ループの先頭へ戻る"],
        ],
    )
    report = fr"""<!doctype html>
<html lang="ja"><meta charset="utf-8"><title>PicoRV32 CPU TOP信号から読む動作概略</title>
<style>
body{{font-family:"Yu Gothic",Meiryo,sans-serif;line-height:1.85;color:#203449;max-width:1180px;margin:32px auto;padding:0 24px}}
h1,h2,h3{{line-height:1.4}}h2{{margin-top:38px;border-bottom:2px solid #3476ac;padding-bottom:7px}}
.lead{{font-size:19px;background:#eaf4fb;padding:20px;border-left:5px solid #3476ac}}
.flow{{display:flex;flex-wrap:wrap;gap:12px;margin:22px 0}}.step{{padding:13px;border:1px solid #9bbad4;border-radius:8px;background:#f2f7fb}}
.note{{background:#fff5da;border-left:5px solid #ce982c;padding:14px}}
.chart{{overflow:auto;background:white;border:1px solid #bbc9d8}}.compact svg{{width:100%;height:auto}}
table{{border-collapse:collapse;display:block;max-width:100%;overflow:auto;margin:18px 0}}td,th{{border:1px solid #bdcbd8;padding:8px 12px;text-align:left;vertical-align:top}}th{{background:#edf4fa}}
code,pre{{font-family:Consolas,monospace}}pre{{white-space:pre-wrap;background:#f3f5f7;padding:14px}}a{{color:#165e9b}}
figure{{margin:20px 0}}figcaption{{font-weight:bold;margin:8px 0}}small{{color:#526a80}}
@media print{{body{{max-width:none;margin:0}}.chart{{overflow:visible}}.chart svg{{width:100%;height:auto;min-width:0}}table{{font-size:9pt}}}}
</style>
<h1>PicoRV32のCPU動作概略<br>CPU TOP直下の信号だけで「何をしているか」を読む</h1>
<p>対象: <a href="wait0.vcd">待ちなしの同じ動作波形</a> ／ 観測範囲: リセット8＋動作160 tick ／ {escape(proof['generated_at'])}</p>
<p class="lead"><strong>一言でいうと:</strong> このCPUはメモリのアドレス<strong>0x3fc</strong>をカウンタとして使い、
<strong>0で初期化 → 読む → 1を足す → 書き戻す → 元の命令へ戻る</strong>というループを実行している。
外部に現れる書込み値は<strong>0, 1, 2, …, 9</strong>と増加する。</p>
<div class="flow"><div class="step">① リセット解除</div><div class="step">② 初期値0を書く</div>
<div class="step">③ 現在値を読む</div><div class="step">④ +1の処理</div>
<div class="step">⑤ 結果を書く</div><div class="step">⑥ PCを戻して③へ ↶</div></div>

<h2>1. 観測するのはTOP直下の12信号</h2>
<p>ここで「第一階層」は<strong>picorv32モジュールのポートと、そのモジュール内に直接宣言された信号</strong>を指す。
TOPポートに加え、CPU動作を代表する内部信号<strong>cpu_state、reg_pc、reg_next_pc</strong>を使う。
子モジュール配下や、デコーダ・ALU・レジスタファイルの詳細信号には入らない。</p>
<pre>CPU TOP: picorv32
  外から見る: resetn、trap、mem_*（通常メモリIF）
  TOP直下の代表内部信号: cpu_state、reg_pc、reg_next_pc
  今回は見ない: デコード詳細、演算オペランド、ALU結果、GPR書込み経路</pre>
{signal_table}
<p>12信号は実際のRTL宣言と照合した。reg_pc等はTOPポートではなく<strong>TOP直下の内部信号</strong>である。
この区別を保ちながら、内部の細かな実装を知らなくてもCPU全体の動きを追う。</p>

<h2>2. CPU状態・PC・メモリ動作を一本の流れで見る</h2>
<figure><figcaption>最初の「初期化→読出し→加算→書戻し→ループ」（前半8〜21、後半22〜36）</figcaption><div class="chart compact">{timeline}</div></figure>
<p><strong>上段:</strong> エッジnの<strong>後</strong>のcpu_stateとreg_pc（Pn）。
<strong>下段:</strong> エッジnで<strong>受理した</strong>命令フェッチ／データ転送（Cn）。
IF行の値は命令アドレス、LOAD/STORE行の値はデータ値。図内の値は16進、横軸のサイクル番号は10進。</p>
<p>状態記号: <strong>F</strong>=fetch、<strong>R</strong>=ld_rs1、<strong>E</strong>=exec、
<strong>L</strong>=ldmem、<strong>S</strong>=stmem。
Fは単に外部メモリを読んでいる状態ではなく、命令開始や命令境界の処理も含む。</p>
{stages}
<p class="note"><strong>観測と解釈の境界:</strong> メモリの「0を読む」「1を書く」とPC／状態の遷移は直接観測できる。
「内部で+1を計算した」という説明は、既知のテストプログラムとその入出力の対応に基づく。
この12信号だけでALU値や汎用レジスタの書込み時点を直接見たとは主張しない。</p>

<h2>3. 外部メモリIFだけでも、読出しと書戻しが分かる</h2>
<pre>受理条件: エッジ直前に mem_valid=1 かつ mem_ready=1
命令fetch: mem_instr=1、mem_wstrb=0
データload: mem_instr=0、mem_wstrb=0
データstore: mem_instr=0、mem_wstrb≠0（今回の32bit書込みはf）</pre>
<figure><figcaption>TOPメモリIFの実測値: C19で0を書き、C24で0を読む</figcaption><div class="chart">{bus}</div></figure>
<p>このWaveDrom図は<strong>エッジ直前Bn</strong>の値。accepted (Cn)行が1の列で受理する。
B19ではaddr=3fc、wstrb=f、wdata=0なので「0を書いた」と分かる。
B24では同じaddr=3fc、wstrb=0、rdata=0なので「0を読んだ」と分かる。
続くC32ではwdata=1を書き戻す。</p>
<p><strong>PCと命令フェッチアドレスが違っても異常とは限らない。</strong>
例えばC17はPC=04のstore処理中だが、バスは次の命令アドレス08を先読みしている。
命令・データで同じメモリポートを使うため、mem_addrだけでなくmem_instrとmem_wstrbも一緒に見る。</p>

<h2>4. PCが戻り、データ値が増えるので「ループ動作」と説明できる</h2>
<p>最初のPCの流れは<strong>00 → 04 → 08 → 0c → 10 → 14 → 08</strong>。
P33ではreg_pc=14に対してreg_next_pc=08となり、P34でreg_pcも08へ変わる。
C35に08の命令を再フェッチし、読出し→加算→書戻しを繰り返す。</p>
<pre>PC 00: データ領域の準備
PC 04: M[0x3fc] = 0
       ┌──────────────────────────┐
PC 08: │ 値を読む                 │
PC 0c: │ 1を足す                  │
PC 10: │ 同じアドレスへ書き戻す   │
PC 14: │ PC=08へ戻る ────────────┘</pre>
<figure><figcaption>0x3fcへの書込み値の推移（書込み受理時点）</figcaption><div class="chart compact">{trend}</div></figure>
<p>初期化のC19で0、その後C32で1、C48で2、…、C160で9。
増分書込みの間隔は<strong>16 tick</strong>で揃う。
これは今回のプログラムとメモリ応答条件での観測値であり、CPU一般の命令性能ではない。
このWaveDrom図は<strong>受理したstoreだけを並べたイベント列</strong>であり、等間隔の時間軸ではない。
実際のサイクル間隔はactual edge行を参照する。TOPの信号そのものではなく受理記録から導出した表示である。</p>

<h2>5. この概略から言えること・言わないこと</h2>
<ul>
<li><strong>言えること:</strong> リセット解除後に命令フェッチを開始し、PCを進め、
0x3fcのデータを更新しながらループしている。観測中trap=0。</li>
<li><strong>直接は見えないこと:</strong> x1/x2の内部値、ALUの計算結果、レジスタ書込みの正確なエッジ。
必要な場合は<a href="WAVEFORM_DETAIL_WAIT0.html">内部挙動の詳細版</a>へ進む。</li>
<li><strong>終端の注意:</strong> C168に9のloadを受理して観測終了。
「全命令が完了した」「そのloadのレジスタ書戻しまで終わった」とはしない。</li>
<li><strong>時刻の注意:</strong> 標準VCDは更新後、受理記録は更新前。
標準VCDでvalidが既に0でも、そのエッジで受理している場合がある。
横軸はtick番号であり、VCDのtimescale表示から物理的なnsや回路遅延を推測しない。</li>
<li><strong>検証の範囲:</strong> 簡易2値シミュレータの今回の波形に対する説明。
標準Verilogシミュレータとの等価性、全命令・全構成の正しさは未検証。</li>
</ul>
<p class="lead"><strong>説明のまとめ:</strong>
「PCで処理の順番を見る」「cpu_stateで処理の種類を見る」
「メモリIFで実際に読んだ値・書いた値を見る」。
この三つを合わせるだけで、TOP直下の信号からCPU全体の動作を概略説明できる。</p>
<details><summary>資料の根拠・再生成</summary>
<p>元のVCDとJSONを、選択した12信号×169時点=<strong>2,028値</strong>で照合。
転送受理60件の内容と、本文の16項目の観測条件も検査済み。
信号がTOPへ直接宣言されていることはRTLのパース結果から確認した。
新しい刺激や別の再シミュレーションは使用していない。</p>
<p>根拠: <a href="wait0_top_overview_evidence.json">検査結果と対象信号一覧</a>。
図はWaveJSONとして保存し、同梱の公式WaveDrom 3.8.0が描画する。
<a href="WAVEDROM_VIEWER.html">ローカルviewer</a>でJSON編集・再描画・SVG保存ができる。
生成: <a href="overview_wait0.py">overview_wait0.py</a>（共通WaveDrom出力処理を使用）。
試行全体は<a href="REPORT.html">実行時系列レポート</a>を参照。</p>
<pre>.\rtl_lite_sim\.venv\Scripts\python.exe .\rtl_lite_sim\external_cases\picorv32\flow_trial_20261119\overview_wait0.py</pre>
</details>
<p><small>このHTMLは図を内包しており単体で共有可能。根拠ファイルや元波形を開く場合のみ、リンク先ファイルが必要。</small></p>
</html>"""
    (HERE / "CPU_TOP_OVERVIEW_WAIT0.html").write_text(
        finish_document(report, "CPU_TOP_OVERVIEW_WAIT0.html"), encoding="utf-8")
    print(json.dumps({"document": "CPU_TOP_OVERVIEW_WAIT0.html", "top_signals": len(SELECTED),
                      "value_comparisons": proof["vcd_json_comparisons"],
                      "claims_passed": len(claims), "transfers_checked": len(transfers)}))


if __name__ == "__main__":
    main()
