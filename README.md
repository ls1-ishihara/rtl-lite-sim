# rtl_lite_sim

AIエージェントがRTL挙動を解析できるようにするための、軽量・自作RTLシミュレータ。
設計方針・決定事項は [docs/design.md](docs/design.md) を参照。
初めて使う場合は [docs/user_guide.md](docs/user_guide.md) を参照。
開発経緯・検証結果・申し送りは [docs/internal_development_history.md](docs/internal_development_history.md) を参照。
RTLをCPU/データパス/制御系などへ分類し、仕様生成の進め方を選ぶ`classify`機能の開発方針は
[docs/classify_roadmap.md](docs/classify_roadmap.md) を参照。

## 現状（フェーズ8まで完了）

- 組み合わせ回路（`assign`）、順序回路（`always_ff`・レジスタ・同期リセット・`if`/`case`）、
  モジュール階層（インスタンス化・パラメータ）に対応
- PicoSoC（`picosoc.v`ほか3ファイル）を無修正で読み込める程度のVerilog構文
  （`` `define``/`` `elsif``、接続式、部分assign、`casez`/`casex`、インスタンスごとのパラメータ特殊化）に対応
- Verilog-2001 形式の RTL で多い構文に対応（Ethernet UDP の試行で追加）。
  - `always @(posedge clk or negedge rst_n)`（`,` 区切りも可）の非同期リセット。本体先頭の `if` 条件で参照する信号をリセットとみなす。
    リセットが有効な間は、`eval()`・`tick()`・`load()` の評価のたびにリセット側の代入を反映する（クロックは従来どおり1系統）
  - `always @(*)`、非 ANSI ポート宣言（`module m(a, b); input a;`）、`parameter`/`localparam` の列挙、空文（`default: ;`）、マクロ外の行末 `\`
  - パラメータを宣言幅で展開する（範囲指定があればその幅、なければ値の式の幅。上書き時は上書き値の幅）。従来は一律32ビットだった
  - UTF-8 で読めないソース（GB2312 のコメントなど）は Latin-1 として読み込む
- 信号値: 0/1の2値のみ（X/Z非対応）
- 刺激シナリオ（JSON）と`Simulator` APIによるテストベンチ駆動
- CLI一発実行（RTL＋シナリオ→チェック結果・波形JSON/VCD/ASCII波形/WaveDrom形式のタイミングチャート）
- `classify_rtl()`によるRTL種別の静的分類、根拠、推奨シナリオの取得（C1/C2実装済み）
- 分類結果からのシナリオ雛形生成（C4）、波形イベント抽出（C5）
- RTLからの第一階層ブロック図（SVG）の作図（`rtlsim diagram`。水平・垂直の線分だけの直交配線、外部ツール不要）

## セットアップ

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e .
```

`-e .`でパッケージをeditableインストールすることで、`PYTHONPATH`を手動で設定しなくても
`python -m rtlsim`や`from rtlsim import ...`がどのディレクトリからでも動作する。

## CLIでの使い方（RTL＋シナリオ→波形確認）

```powershell
.venv\Scripts\python.exe -m rtlsim run examples/counter.sv scenarios/counter_basic.json `
    --out waveform.json --vcd waveform.vcd --ascii waveform.txt
```

- 標準出力にチェック結果（`[OK]`/`[NG]`）と`PASSED`/`FAILED`を表示（失敗時は終了コード1）
- `--out`: 波形をJSON形式で出力
- `--vcd`: GTKWave等の波形ビューアで開けるVCD形式で出力
- `--ascii`: 追加ツール不要のテキスト波形表を出力
- `--wavejson`: WaveDrom で描けるタイミングチャート（WaveJSON）を出力。列 n はエッジ n の後の1周期で、
  エッジ n+1 の直前の値を置く（エッジ n+1 で取り込まれる入力と、エッジ n で更新されたレジスタが同じ列に並ぶ）。
  `--wavejson-signals count,st=state`（`表示名=信号名` も可。省略時はクロック以外のトップのポート）、
  `--wavejson-start`/`--wavejson-end`（周期の範囲）、`--wavejson-hscale`（横倍率）で調整できる

同梱の軽量GUIビューアで波形を開く場合:

```powershell
.venv\Scripts\python.exe -m waveform_viewer waveform.vcd
```

詳細は [waveform_viewer/README.md](waveform_viewer/README.md) を参照。

## RTL分類

RTLを解析して、主分類・信頼度スコア・根拠・推奨シナリオを表示できます。

```powershell
.venv\Scripts\python.exe -m rtlsim classify examples\alu.sv
.venv\Scripts\python.exe -m rtlsim classify ..\third_party\picorv32\picorv32.v --json
.venv\Scripts\python.exe -m rtlsim classify examples\alu.sv --template
```

`--json`を指定すると、AIエージェントが後続処理へ渡しやすい構造化結果になります。
分類は静的なトリアージであり、RTLの機能的正しさを証明するものではありません。

複数ファイルで構成されたRTLは、`run`のRTL引数を複数指定できます。

```powershell
.venv\Scripts\python.exe -m rtlsim run rtl\datapath.sv rtl\controller.sv rtl\top.sv `
  scenarios\top.json --top top --vcd waveform.vcd
```

Python APIでは、分類結果に応じたイベント抽出を利用できます。

```python
from rtlsim import classify_rtl, extract_events_for_classification

classification = classify_rtl(open("rtl/top.sv", encoding="utf-8").read(), top="top")
events = extract_events_for_classification(classification, result.waveform, result.pre_edge_waveform)
```

CPUのvalid/ready転送はクロックエッジ直前の値でのみ判定できるため、`RunResult.pre_edge_waveform`
（`Simulator.pre_edge_waveform()`）を渡してください。省略するとエッジ後の波形で数え、
取りこぼしの可能性を示す警告が結果に付きます。`--template`の雛形は入力ポートのみを設定し、
active-lowリセットを解除します。

刺激シナリオのスキーマ（`set`/`tick`/`expect`/`expect_all`/`table`）は
[docs/design.md](docs/design.md)の「フェーズ5で確定した刺激シナリオスキーマ」を参照。
サンプルは [scenarios/](scenarios) 以下。

## ブロック図の作図（rtlsim diagram）

RTLから第一階層ブロック図をSVGで作図できます。Graphviz等の外部ツールは不要です。

```powershell
.venv\Scripts\python.exe -m rtlsim diagram examples\top_dual_counter.sv --out top_dual_counter.svg
.venv\Scripts\python.exe -m rtlsim diagram ..\third_party\picorv32\picosoc\picosoc.v ..\third_party\picorv32\picorv32.v `
  ..\third_party\picorv32\picosoc\spimemio.v ..\third_party\picorv32\picosoc\simpleuart.v --top picosoc --out picosoc.svg
```

- 図に描くもの:
  - ブロックは、`--top`モジュール直下のインスタンス、グルー論理（`assign`/`always`を読み書きの繋がりでまとめたもの）、入出力ポート群。
  - エッジは「信号を書くブロック → 読むブロック」。ビット幅の合計と、根拠の`ファイル:行`が付く。
- 配線:
  - 既定は直交配線。水平・垂直の線分だけで描き、曲がりは1本あたり0回か2回。
  - `--style curved`を指定すると、後処理をしない曲線版になる。
- `--param NAME=VALUE`: トップのパラメータを上書きする（`#(...)`相当、複数指定可）。
- `--config`: ブロック名・ポート群・節見出しなどを、作図設定のJSONで与える。
  - 子インスタンスの無いフラットなモジュール（PicoRV32コアなど）は、`{"mode": "sections", "sections": "auto"}`を指定すると、ソース中の節見出しコメントで機能ブロックに分けられる。
- `--graph-json`: ブロック・エッジ・根拠・経路の統計をJSONで出力する。
- 標準出力には、ブロック数・エッジ数・図の寸法・曲がりの総数・交差数を表示する。入力に誤りがあれば`error: ...`を表示し、終了コード1で終わる。

設定キーの一覧は [docs/user_guide.md](docs/user_guide.md) の「9. ブロック図を作図する」を参照。Python APIでは
`rtlsim.structure.load_scope()` → `rtlsim.blockdiag.complete_config()` / `build_graph()` / `render_svg()`の順に呼ぶ。

## サンプルRTLテストセット（動作確認・使用感の確認用）

`scenarios/manifest.json`に、`examples/`配下の全サンプルRTLとシナリオの対応を登録している。
一括実行するには:

```powershell
.venv\Scripts\python.exe -m rtlsim suite scenarios/manifest.json
```

| サンプル | 内容 |
|---|---|
| `mux2.sv` | 2to1セレクタ（三項演算子） |
| `counter.sv` | always_ff + if/elseによる同期リセット付きカウンタ |
| `top_and3.sv` | 同一モジュールを2段インスタンス化した組み合わせ回路の階層 |
| `top_scaler.sv` | パラメータ上書きの確認 |
| `shift_register.sv` | 連結(`{}`)とpart-select(`data[6:0]`)を使ったシフトレジスタ |
| `alu.sv` | `case`文による演算選択付きレジスタALU |
| `bit_reverse.sv` | 多数のbit-selectと連結を使った組み合わせ回路 |
| `top_dual_counter.sv` | 1ファイル内の複数モジュール定義＋同一モジュールを2インスタンス化した階層設計 |

## 外部RTLケース: PicoRV32

PicoRV32フルコアは、既定構成の小プログラムについて実行・VCD取得・ロード/加算/ストアの
期待値照合まで確認済みです。標準Verilogシミュレータとの等価性や全構成の対応は未検証です。
分類からテストベンチ生成、待ち時間あり/なしの実行、内部信号のタイミングチャート作成までの
[試行記録（2026-11-19、図を内包したHTML）](rtl_lite_sim/external_cases/picorv32/flow_trial_20261119/REPORT.html)には、
既存雛形の停止原因、イベント抽出の観測位相の問題、再現手順と改善案をまとめています。
待ちなしの1波形を命令・信号・サイクルごとに追う
[内部挙動の詳細解説](rtl_lite_sim/external_cases/picorv32/flow_trial_20261119/WAVEFORM_DETAIL_WAIT0.html)も参照できます。
短時間でCPU全体の動きを把握するには、PC・状態・通常メモリIFに絞った
[CPU TOP信号から読む動作概略](rtl_lite_sim/external_cases/picorv32/flow_trial_20261119/CPU_TOP_OVERVIEW_WAIT0.html)を参照してください。
上記3資料の全11図はWaveJSONを内包し、同梱の公式WaveDrom 3.8.0で描画します。
HTML単体でオフライン閲覧できます（JavaScript有効が必要）。
[ローカルWaveDrom viewer](rtl_lite_sim/external_cases/picorv32/flow_trial_20261119/WAVEDROM_VIEWER.html)では、
図の選択、標準JSONの編集・読込み、再描画、SVG保存が可能です。
元JSONは各図の展開欄および[wavejson/](rtl_lite_sim/external_cases/picorv32/flow_trial_20261119/wavejson/)から参照できます。
PRE/POST観測位相と受理イベントを分離して保持します。カウンター図のみ等時間間隔ではなくstoreイベント順です。
再生成は同フォルダーの`run_trial.py`、`explain_wait0.py`、`overview_wait0.py`をこの順で実行します。
RTLからPicoSoC第一階層・PicoRV32コア内部のブロック図（SVG）を自動生成できるかを検討した
[ブロック図作図の試行記録（2026-12-09）](rtl_lite_sim/external_cases/picorv32/block_diagram_trial_20261209/REPORT.md)もあります（[概要版](rtl_lite_sim/external_cases/picorv32/block_diagram_trial_20261209/SUMMARY.md)）。
rtl_lite_simとpyslangの2経路で構造を抽出し、両者の一致を確認しています。第1ラウンドでは前処理シムで文法の不足を補い、第2ラウンドでrtl_lite_simの文法を改善してシムを不要にしました。
第3ラウンドでは配置を見直す後処理を加え、エッジを水平・垂直の線分と90°の曲がり（1本あたり0回か2回）だけで描くようにしました。
第4ラウンドで作図器と構造抽出を本体（`rtlsim diagram`）へ取り込み、本体のCLIで試行の3図をバイト単位で同一に再現できることを確認しています。
PicoRV32内の実モジュール`picorv32_regs`を抽出したケースも実行・波形取得まで確認済みです。

```powershell
.venv\Scripts\python.exe -m rtlsim run rtl_lite_sim\external_cases\picorv32\picorv32_regs_only.v `
  rtl_lite_sim\external_cases\picorv32\picorv32_regs_basic.json `
  --vcd rtl_lite_sim\external_cases\picorv32\picorv32_regs_basic.vcd `
  --ascii rtl_lite_sim\external_cases\picorv32\picorv32_regs_basic.txt
```

フルコアの対応状況は [compatibility_report.json](rtl_lite_sim/external_cases/picorv32/compatibility_report.json) を参照してください。

公式`testbench_ez.v`相当の簡易メモリ応答シナリオ（6命令メモリ、80サイクル）:

```powershell
.venv\Scripts\python.exe -m rtlsim run ..\third_party\picorv32\picorv32.v `
  rtl_lite_sim\external_cases\picorv32\picorv32_ez_memory.json `
  --vcd rtl_lite_sim\external_cases\picorv32\picorv32_ez_memory.vcd `
  --ascii rtl_lite_sim\external_cases\picorv32\picorv32_ez_memory.txt
```

## 外部RTLケース: Ethernet UDP

ギガビット Ethernet の UDP 送受信 RTL（[maxs-well/Ethernet-design-verilog](https://github.com/maxs-well/Ethernet-design-verilog)、GPL-2.0）を
`third_party/Ethernet-design-verilog` にクローンし、内容推定、ブロック図、内部信号を駆動するテストベンチ、VCD、
WaveDrom のタイミングチャートを試しました。
結論と問題の一覧は [試行報告（2026-12-23）](external_cases/ethernet_udp/trial_20261223/REPORT.md) に、
実行の経過は [作業記録](external_cases/ethernet_udp/trial_20261223/WORKLOG.md) にあります。
この試行で見つかった構文の不足（非同期リセット、非 ANSI ポートなど）とパラメータ幅の問題は本体で解消し、
元の RTL を書き換えずに実行できます（Quartus の IP `io_buf` だけはスタブで補います）。

## Python APIとしての使い方

```python
from rtlsim import Simulator

sim = Simulator()
sim.load(open("examples/counter.sv", encoding="utf-8").read())
sim.set("rst", 1)
sim.tick()
sim.set("rst", 0)
sim.set("enable", 1)
sim.tick(3)
print(sim.get("count"))            # -> 3
print(sim.export_waveform_json())  # 波形ログ(JSON)
print(sim.signal_info())           # 信号一覧(種別・ビット幅)
print(sim.expect("count", 3))      # 期待値チェック結果
print(sim.export_vcd())            # VCD形式の波形
print(sim.ascii_waveform())        # テキスト形式の波形
print(sim.export_wavejson(["count", "enable"], title="counter"))  # WaveDrom形式(WaveJSONのdict)
```

階層設計の例（`top` を明示指定）:

```python
sim.load(open("examples/top_and3.sv", encoding="utf-8").read(), top="top_and3")
```

シナリオランナーを直接使う場合:

```python
from rtlsim import run_scenario_file

result = run_scenario_file("examples/counter.sv", "scenarios/counter_basic.json")
print(result.passed, result.checks)
```

RTL分類をPython APIから確認する場合:

```python
from rtlsim import classify_rtl

classification = classify_rtl(open("examples/alu.sv", encoding="utf-8").read())
print(classification.primary_type)
print(classification.recommended_scenario)
print(classification.evidence)
```

## テスト実行

```powershell
.venv\Scripts\python.exe tests\test_phase1_comb.py
.venv\Scripts\python.exe tests\test_phase2_seq.py
.venv\Scripts\python.exe tests\test_phase3_hierarchy.py
.venv\Scripts\python.exe tests\test_phase4_waveform.py
.venv\Scripts\python.exe tests\test_phase5_scenario.py
.venv\Scripts\python.exe tests\test_phase6_runner.py
.venv\Scripts\python.exe tests\test_phase7_cli.py
.venv\Scripts\python.exe tests\test_phase8_waveform_export.py
.venv\Scripts\python.exe tests\test_examples_suite.py
.venv\Scripts\python.exe tests\test_verilog_grammar_ext.py
.venv\Scripts\python.exe tests\test_blockdiag.py
```



## リポジトリ構成と外部RTL

- 管理対象: `src/`, `tests/`, `examples/`, `scenarios/`, `docs/`, `waveform_viewer/`。外部ケースは [単体版の `external_cases`](rtl_lite_sim/external_cases/) で管理します。
- 管理対象外（`.gitignore`）: `.venv/`, `__pycache__/`, `*.vcd`（`waveform.vcd` 以外）, `*.log`, `docs/*.pdf`（同名の `.md` が正本。PDFが必要な場合は `.md` から生成する）, 外部ケースの生成ログ・波形ダンプ。
- PicoRV32 など外部RTLは同梱しません。PicoRV32関連のテストと試行スクリプトは、このリポジトリの親ディレクトリに `third_party/picorv32` を置いたときだけ実行されます（無い場合、テストはスキップ扱いで通過します）。
- Ethernet UDP の試行は [単体版の rtl_lite_sim](rtl_lite_sim/README.md) にあります。外部 RTL の配置と実行方法は [Ethernet UDP の試行報告](rtl_lite_sim/external_cases/ethernet_udp/trial_20261223/REPORT.md) を参照してください。

```powershell
git clone https://github.com/YosysHQ/picorv32 ..\third_party\picorv32
```