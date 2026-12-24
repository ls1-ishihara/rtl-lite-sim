# rtl_lite_sim

AIエージェントがRTL挙動を解析できるようにするための、軽量・自作RTLシミュレータ。
設計方針・決定事項は [docs/design.md](docs/design.md) を参照。
初めて使う場合は [docs/user_guide.md](docs/user_guide.md) を参照。
開発経緯・検証結果・申し送りは [docs/internal_development_history.md](docs/internal_development_history.md) を参照。
RTLをCPU/データパス/制御系などへ分類し、仕様生成の進め方を選ぶ`classify`機能の開発方針は
[docs/classify_roadmap.md](docs/classify_roadmap.md)、実装状況は [docs/classify_status.md](docs/classify_status.md) を参照。

## 現状（フェーズ8まで完了）

- 組み合わせ回路（`assign`）、順序回路（`always_ff`・レジスタ・同期リセット・`if`/`case`）、
  モジュール階層（インスタンス化・パラメータ）に対応
- PicoSoC（`picosoc.v`ほか3ファイル）を無修正で読み込める程度のVerilog構文
  （`` `define``/`` `elsif``、接続式、部分assign、`casez`/`casex`、インスタンスごとのパラメータ特殊化）に対応
- 位置指定のインスタンス接続（`m u(a, , y);`。空の接続も可。名前付き接続との混在は不可）、
  `$clog2(式)`、`#(parameter A = 1, B = 2)` のような `parameter` を省いたヘッダのパラメータに対応
- 信号値: 0/1の2値のみ（X/Z非対応）
- 刺激シナリオ（JSON）と`Simulator` APIによるテストベンチ駆動
- CLI一発実行（RTL＋シナリオ→チェック結果・波形JSON/VCD/ASCII波形）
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
- `--events-json`: 分類に基づくパルス/トランザクション/レイテンシイベントをJSONで出力
- `--wavejson`: WaveDrom 用のタイミングチャートを出力
- `--wavesvg`: 同じタイミングチャートを静的な SVG で出力（WaveDrom・ブラウザの JavaScript 不要。
  `--wavejson-signals`/`--wavejson-start`/`--wavejson-end`/`--wavejson-hscale` を共用）。
  Python からは `rtlsim.wavejson_to_svg(chart)` で WaveJSON を SVG にできる。対応するのは
  `export_wavejson()` が出す記述を含む WaveJSON の一部（クロック・0/1・データ・x・z・`|`・`head`/`foot` の
  `text`/`tick`/`every`・`config.hscale`）で、それ以外（グループ、`node`/`edge` の矢印など）はエラーにする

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

## 波形イベント抽出（C5）

実行時に分類に応じたイベントをJSONで抽出できます。

```powershell
.venv\Scripts\python.exe -m rtlsim run rtl/top.sv scenarios/top.json --top top --events-json events.json
```

CPUでは`mem_valid && mem_ready`の受理トランザクション、制御系ではHighパルス、データパスでは入力validから出力validまでのレイテンシを抽出します。CPUの転送判定にはクロックエッジ直前の波形を使います。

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
[試行記録（2026-11-19、図を内包したHTML）](external_cases/picorv32/flow_trial_20261119/REPORT.html)には、
既存雛形の停止原因、イベント抽出の観測位相の問題、再現手順と改善案をまとめています。
待ちなしの1波形を命令・信号・サイクルごとに追う
[内部挙動の詳細解説](external_cases/picorv32/flow_trial_20261119/WAVEFORM_DETAIL_WAIT0.html)も参照できます。
短時間でCPU全体の動きを把握するには、PC・状態・通常メモリIFに絞った
[CPU TOP信号から読む動作概略](external_cases/picorv32/flow_trial_20261119/CPU_TOP_OVERVIEW_WAIT0.html)を参照してください。
上記3資料の全11図はWaveJSONを内包し、同梱の公式WaveDrom 3.8.0で描画します。
HTML単体でオフライン閲覧できます（JavaScript有効が必要）。
[ローカルWaveDrom viewer](external_cases/picorv32/flow_trial_20261119/WAVEDROM_VIEWER.html)では、
図の選択、標準JSONの編集・読込み、再描画、SVG保存が可能です。
元JSONは各図の展開欄および[wavejson/](external_cases/picorv32/flow_trial_20261119/wavejson/)から参照できます。
PRE/POST観測位相と受理イベントを分離して保持します。カウンター図のみ等時間間隔ではなくstoreイベント順です。
再生成する場合は、親ワークスペースの `waveform_viewer` を使える環境で、同フォルダの `run_trial.py`、`explain_wait0.py`、`overview_wait0.py` を順に実行します。保存済みの HTML を閲覧するだけなら `waveform_viewer` は不要です。
RTLからPicoSoC第一階層・PicoRV32コア内部のブロック図（SVG）を自動生成できるかを検討した
[ブロック図作図の試行記録（2026-12-09）](external_cases/picorv32/block_diagram_trial_20261209/REPORT.md)もあります（[概要版](external_cases/picorv32/block_diagram_trial_20261209/SUMMARY.md)）。
rtl_lite_simとpyslangの2経路で構造を抽出し、両者の一致を確認しています。第1ラウンドでは前処理シムで文法の不足を補い、第2ラウンドでrtl_lite_simの文法を改善してシムを不要にしました。
第3ラウンドでは配置を見直す後処理を加え、エッジを水平・垂直の線分と90°の曲がり（1本あたり0回か2回）だけで描くようにしました。
第4ラウンドで作図器と構造抽出を本体（`rtlsim diagram`）へ取り込み、本体のCLIで試行の3図をバイト単位で同一に再現できることを確認しています。
PicoRV32内の実モジュール`picorv32_regs`を抽出したケースも実行・波形取得まで確認済みです。

```powershell
.venv\Scripts\python.exe -m rtlsim run external_cases\picorv32\picorv32_regs_only.v `
  external_cases\picorv32\picorv32_regs_basic.json `
  --vcd external_cases\picorv32\picorv32_regs_basic.vcd `
  --ascii external_cases\picorv32\picorv32_regs_basic.txt
```

フルコア対応状況は [external_cases/picorv32/compatibility_report.json](external_cases/picorv32/compatibility_report.json) を参照。

公式`testbench_ez.v`相当の簡易メモリ応答シナリオ（6命令メモリ、80サイクル）:

```powershell
.venv\Scripts\python.exe -m rtlsim run ..\third_party\picorv32\picorv32.v `
  external_cases\picorv32\picorv32_ez_memory.json `
  --vcd external_cases\picorv32\picorv32_ez_memory.vcd `
  --ascii external_cases\picorv32\picorv32_ez_memory.txt
```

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
.venv\Scripts\python.exe -m unittest discover -s waveform_viewer\tests -t .
```



## リポジトリ構成と外部RTL

- 管理対象: `src/`, `tests/`, `examples/`, `scenarios/`, `docs/`, `waveform_viewer/`, `external_cases/`（スクリプト・シナリオ・HTMLレポート・WaveJSON・検証結果JSON）。
- 管理対象外（`.gitignore`）: `.venv/`, `__pycache__/`, `*.vcd`, `*.log`, `docs/*.pdf`, 外部ケースの生成ログ・波形ダンプ。VCD は CLI の例とテストで生成します。
- 外部 RTL は同梱しません。このフォルダと同じ階層の `third_party` に置きます。PicoRV32 を使うテストは、対応するクローンがなければスキップします。
- PicoRV32、Ethernet UDP、Motion Estimation の試行データは、このフォルダの `external_cases/` にあります。
- [Ethernet UDP の試行報告](external_cases/ethernet_udp/trial_20261223/REPORT.md) に、外部 RTL の取得と成果物の再生成手順を記載しています。Ethernet UDP の再現に PicoRV32 の試行は不要です。解析結果は [1 枚の仕様書](external_cases/ethernet_udp/trial_20261223/SPEC.html) にまとめています。
- Motion Estimation（16×16 全探索 SAD のシストリックアレイ）の解析結果は [仕様書](external_cases/motion_estimation/trial_20261224/SPEC.md)、作業の経過は [作業記録](external_cases/motion_estimation/trial_20261224/WORKLOG.md) にあります。タイミングチャートは `--wavesvg` と同じ SVG で、Markdown のプレビューでそのまま表示できます。

```powershell
git clone https://github.com/YosysHQ/picorv32 ..\third_party\picorv32
```
