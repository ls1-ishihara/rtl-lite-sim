# rtl_lite_sim 内部開発振り返り

## 文書の目的

本資料は、`rtl_lite_sim`開発におけるAIエージェントとのやり取り、方針決定、実装の進展、検証結果、問題と修正、今後の申し送りを内部共有するための記録である。

使用者向けの操作手順は [user_guide.md](user_guide.md)、現在の設計仕様は [design.md](design.md)、`classify`機能の計画は [classify_roadmap.md](classify_roadmap.md) を参照する。

## 1. 開発開始時の背景

### 当初のワークスペース

- ワークスペース: `work_GitHubCopilot`
- 初期ファイル:
  - `generate_rgba_raw.cpp`
  - `generate_rgba_raw.py`
  - `generate_rggb_bayer_raw.cpp`
  - `generate_rggb_bayer_raw.py`
  - `README.md`
  - `rggb_raw20_driver_tb.sv`
- 既存のSystemVerilogテストベンチは、RAW20ファイルを読み込み、`vsync`、`hsync`、`enable`、`data[159:0]`、`pixel_valid[7:0]`を駆動する構成だった。
- この既存環境にはIcarus Verilogの実行例があったが、新規シミュレータ開発の出発点はPythonでRTLを直接解釈する構想だった。

### 最初に合意した目的

主目的は、AIエージェントがRTL挙動を解析できる軽量RTLシミュレータを作ることだった。特に次の流れを目標とした。

```text
RTL + 付随情報
  -> シミュレーション
  -> 波形
  -> AIエージェントによる挙動解析
  -> 設計仕様・タイミングチャートの作成
```

## 2. 初期の設計判断

### スクラッチ実装を選択

既存シミュレータのラッパーではなく、自作RTL実行エンジンを作る方針になった。ただし、対象はSystemVerilog全体ではなく、段階的に拡張する合成可能サブセットとした。

### テストベンチの扱い

SystemVerilogのテストベンチをそのまま解釈するのではなく、次の分担にした。

- DUT: 合成可能なRTLを`rtl_lite_sim`で解析・実行
- テストベンチ: AIエージェント/Python側の`Simulator` APIやシナリオJSON
- 対象外: `$fopen`、`task`、任意の`#delay`など、シミュレーション専用記述

この切り分けにより、初期から`$fopen`等を実装する複雑さを避け、AIが入力駆動と期待値検証を生成できる形を優先した。

### サイクルベースモデル

初期シミュレーションモデルはイベント駆動ではなくサイクルベースとした。

- `tick()` 1回をクロックの有効エッジ1回とする
- 組み合わせ回路を評価する
- `always_ff`の次状態を計算する
- 非ブロッキング代入の結果を同時コミットする

理由は、合成可能RTLの初期検証ではタイムスケールやデルタサイクルより、クロック単位の挙動・レイテンシ・制御信号の方が重要だったためである。

### 2値モデル

信号値は0/1の2値に限定した。X/Zは初期対象外としたが、PicoRV32対応の途中で`32'bx`、`'bx`などを読む必要が出たため、現実装ではX/Zを0へ縮退している。この扱いは厳密なVerilogシミュレーションではないため、仕様書生成時には明記が必要である。

### 単一クロック

初期は単一クロックドメインとした。複数クロックドメインは将来拡張項目である。

### パーサー

Pythonの`lark`を採用し、文法を`grammar.lark`へ分離した。`ply`との比較では、次の理由でlarkを選択した。

- EBNF風の文法を別ファイルに保てる
- TransformerでASTへ変換しやすい
- LALRを使えば初期用途に十分な速度が見込める
- 文法拡張時の見通しがよい

## 3. 実装フェーズの進展

### Phase 1: 組み合わせ回路

対象:

- 単一モジュール
- ポート、`wire`/`logic`
- `assign`
- 算術、比較、論理、ビット演算
- 三項演算子、連結、複製
- bit-select、part-select

実装:

- lark grammar
- AST dataclass
- 式評価器
- assign依存グラフのトポロジカルソート
- 組み合わせループ検出

サンプル:

- `examples/mux2.sv`

検証:

- muxの`sel=0/1`
- bit-select/concat
- 組み合わせループ検出

コミット:

```text
8f47236 phase1: rtl_lite_sim - comb-only RTL simulator (lark parser + evaluator)
```

### Phase 2: 順序回路

対象:

- `always_ff @(posedge/negedge clk)`
- 非ブロッキング代入`<=`
- `if/else`
- `case/default`
- 同期リセット
- 多重ドライバ検出

API:

- `Simulator.tick(n)`
- レジスタ状態保持

サンプル:

- `examples/counter.sv`

検証:

- 同期リセット
- カウントアップ
- 4bit wrap-around
- `assign`と`always_ff`の多重ドライバ検出

コミット:

```text
16d7de7 phase2: rtl_lite_sim - always_ff registers, sync reset, if/case, non-blocking assign
```

### Phase 3: モジュール階層

対象:

- 複数モジュール定義
- 名前付きポート接続
- インスタンス化
- パラメータ上書き

実装方式は階層評価器を新規に複雑化するのではなく、`elaborate.py`でフラット化する方式とした。

- インスタンス内部信号を`instance.signal`へリネーム
- 親子ポート接続を`assign`へ変換
- 既存の単一モジュール評価器を再利用

サンプル:

- `examples/top_and3.sv`
- `examples/top_scaler.sv`

既知の制限:

- パラメータによるビット幅式は初期非対応
- 名前付き接続のみ
- 再帰的インスタンス化は非対応

コミット:

```text
3b6dfc7 phase3: rtl_lite_sim - module hierarchy (instances, parameters) via flattening
```

### Phase 4: 波形とAI向けAPI

追加API:

- `waveform()`
- `export_waveform_json()`
- `signal_info()`
- `expect()`

波形はサイクルごとの差分形式とした。

```json
{"cycle": 3, "changes": {"data_valid": 1, "count": 5}}
```

コミット:

```text
c5546d4 phase4: rtl_lite_sim - waveform JSON export, signal_info/expect AI-facing API
```

## 4. RTL + 付随情報から波形を得る流れ

### Phase 5: シナリオスキーマ

手順列方式を採用した。

```json
{
  "top": "counter",
  "steps": [
    {"set": {"rst": 1, "enable": 0}},
    {"tick": 1},
    {"expect": {"signal": "count", "value": 0}}
  ]
}
```

ステップ:

- `set`
- `tick`
- `expect`
- `expect_all`
- `table`
- 後にCPU向け`memory_model`を追加

値表記:

- JSON整数
- `4'b1010`
- `0x1A`
- `0b1010`

コミット:

```text
f18f6c2 phase5: rtl_lite_sim - stimulus scenario schema (steps: set/tick/expect/table) + literal parser
```

### Phase 6: シナリオランナー

追加:

- `run_scenario()`
- `run_scenario_file()`
- `RunResult`

期待値検証前に`sim.eval()`を呼び、`set`直後の組み合わせ出力も最新状態で確認できるようにした。チェック失敗後も実行を継続し、波形全体と失敗箇所を同時に取得する設計にした。

コミット:

```text
f179fd4 phase6: rtl_lite_sim - scenario runner (run_scenario/run_scenario_file)
```

### Phase 7: CLI

追加:

```powershell
python -m rtlsim run <rtl> <scenario>
```

出力:

- `[OK]`/`[NG]`
- `PASSED`/`FAILED`
- 成功終了コード0
- チェック失敗終了コード1

コミット:

```text
f72f5dc phase7: rtl_lite_sim - CLI (python -m rtlsim run) for RTL+scenario execution
```

### Phase 8: VCD/ASCII波形

追加:

- `Simulator.export_vcd()`
- `Simulator.ascii_waveform()`
- CLIの`--vcd`
- CLIの`--ascii`

コミット:

```text
95274b6 phase8: rtl_lite_sim - VCD/ASCII waveform export, CLI --vcd/--ascii options
```

この時点で以下が成立した。

```text
RTL + シナリオJSON
  -> CLI実行
  -> 期待値判定
  -> JSON/VCD/ASCII波形
```

## 5. 使用感確認用サンプルRTL

カウンタだけでは機能の偏りがあるため、次のサンプルを追加した。

- `mux2.sv`: 三項演算子による2to1 mux
- `counter.sv`: 同期リセット付きカウンタ
- `top_and3.sv`: 階層化された3入力AND
- `top_scaler.sv`: パラメータ上書き
- `shift_register.sv`: 連結とpart-select
- `alu.sv`: `case`と加減算/AND/OR
- `bit_reverse.sv`: bit-selectと連結
- `top_dual_counter.sv`: 同一子モジュールの2インスタンス化

`scenarios/manifest.json`をテストセットの管理表とし、次で全例を実行できるようにした。

```powershell
python -m rtlsim suite scenarios/manifest.json
```

テスト:

- `tests/test_examples_suite.py`
- manifestに全`.sv`が登録されていることも検証

コミット:

```text
778f7f8 rtl_lite_sim: add sample RTL test set (shift_register/alu/bit_reverse/top_dual_counter) + manifest/suite runner; fix part-select grammar ambiguity
```

## 6. 開発中に見つかった重要な不具合

### 6.1 `src`レイアウトによるimport失敗

現象:

```text
No module named rtlsim
```

原因:

- パッケージは`src/rtlsim`にある
- プロジェクトが未インストール
- `src`がPythonのimport pathに入っていない

暫定確認では`PYTHONPATH=src`で動いた。恒久対応として`pyproject.toml`を追加し、editable installを採用した。

```powershell
.venv\Scripts\python.exe -m pip install -e .
```

コミット:

```text
2107004 rtl_lite_sim: add pyproject.toml for editable install (fixes 'No module named rtlsim')
```

### 6.2 part-select文法の曖昧性

当初、次の2規則が衝突した。

```text
postfix "[" INT ":" INT "]"
postfix "[" expr "]"
```

`data[6:0]`がパースできない問題が、bit-selectしか含まない既存テストでは見つからなかった。

修正:

- part-selectのmsb/lsbも`expr`としてパース
- Transformerで定数リテラルだけを許可
- `shift_register.sv`をテストセットへ追加して再発防止

### 6.3 larkのplaceholder

larkはオプショナル要素を`None`としてTransformerへ渡す場合がある。特にmodule headerのoptional parameter listで、`None`を処理せずport listを読み飛ばす問題が発生した。

教訓:

- `[]`オプションと`?rule`インライン化は挙動が異なる
- optional childの有無をTransformerで明示的に処理する
- 文法変更後はASTを直接出力して確認する

## 7. PicoRV32対応への拡張

### 7.1 cloneと初期解析

GitHubから次をcloneした。

```text
https://github.com/YosysHQ/picorv32.git
```

配置:

```text
third_party/picorv32
```

PicoRV32はRV32IMC CPUで、`picorv32.v`には複数の関連モジュールが含まれる。

### 7.2 直行を避けた到達点

フルCPUを最初から動かそうとして堂々巡りになったため、次の順に切り替えた。

1. `picorv32_regs`を抽出した小規模RTLを動かす
2. メモリ配列・動的インデックス・配列への非ブロッキング代入を実装
3. parameter/localparamとメモリ範囲式を追加
4. generate-ifをパラメータ値で枝刈り
5. `always @*`とblocking代入を追加
6. forループを実行
7. bit/part/concat/indexed part lvalueを追加
8. reduction、`$signed`/`$unsigned`、`>>>`、文字列、based literalを追加
9. 簡易条件付きプリプロセッサを追加
10. フル`picorv32.v`のreset smokeを実行
11. memory_modelで命令フェッチ/ロード/ストアを観測

### 7.3 `picorv32_regs`到達点

抽出RTL:

- `external_cases/picorv32/picorv32_regs_only.v`

シナリオ:

- `external_cases/picorv32/picorv32_regs_basic.json`

確認:

- x1相当書き込みとreadback
- x2相当書き込みとreadback
- `wen=0`で保持
- メモリ配列のVCD/ASCII出力

コミット:

```text
3b567b0 rtl_lite_sim: add PicoRV32 regs milestone (memory arrays, dynamic indexing, VCD smoke)
```

### 7.4 フルPicoRV32構文到達

`picorv32.v`を全モジュールまでparse/loadできる状態に到達した。

主な追加項目:

- Verilog directiveの処理
- parameter/localparam式の定数畳み込み
- parameter依存メモリ範囲
- generate-if枝選択
- Verilog `always @*`
- blocking assignment
- for loop
- concat/indexed part-select lvalue
- reduction演算
- signed/unsigned cast
- 条件付きプリプロセッサ

コミット群:

```text
ddcf149 rtl_lite_sim: add constant-folded parameter expressions and memory range support for PicoRV32
f6d5399 rtl_lite_sim: add parameter-aware generate-if pruning for PicoRV32
11ddcdb rtl_lite_sim: execute always-star combinational blocks with blocking assignments
a4d77ca rtl_lite_sim: execute procedural for loops in always blocks
0e43dd5 rtl_lite_sim: support richer lvalue bit/part-select assignments
a559cec rtl_lite_sim: add reduction operator support for PicoRV32
63d71a5 rtl_lite_sim: support concat lvalue assignments and signed casts
80282f7 rtl_lite_sim: parse and smoke-run full PicoRV32 with preprocessor/casts/indexed-select support
```

### 7.5 reset smoke

シナリオ:

- `external_cases/picorv32/picorv32_reset_smoke.json`

結果:

- reset中の`trap == 0`
- reset解除後の`mem_valid == 1`
- VCD/ASCII生成成功

### 7.6 公式testbench_ez相当のmemory_model

PicoRV32のnative memory interfaceに対して、シナリオ内の`memory_model`が反応するようにした。

メモリモデルの動作:

- `mem_valid`を観測
- `mem_ready`が未成立ならアクセスとして処理
- `mem_addr >> 2`でwordを選択
- `mem_rdata`を返す
- `mem_wstrb`に応じてbyte単位で書き換え
- 各サイクルでtick

シナリオ:

- `external_cases/picorv32/picorv32_ez_memory.json`

搭載プログラム:

```text
0: 32'h3fc00093  li   x1,1020
1: 32'h0000a023  sw   x0,0(x1)
2: 32'h0000a103  lw   x2,0(x1)
3: 32'h00110113  addi x2,x2,1
4: 32'h0020a023  sw   x2,0(x1)
5: 32'hff5ff06f  j    <loop>
```

80サイクル実行の結果:

- memory transactions: 30
- writes: 5
- `trap == 0`
- VCD/ASCII生成成功
- `waveform_viewer`で268信号を認識

コミット:

```text
782157b rtl_lite_sim: add PicoRV32 ez memory-response scenario and runner memory model
```

## 8. classify機能の追加

### 背景

CPU、データパス、タイミングコントローラなどで、適切なシナリオや仕様化方法が異なる。そのため、RTLを解析して次の一手を選ぶトリアージ機能を設計した。

### C1/C2

追加:

- `FeatureSummary`
- `ClassificationResult`
- `extract_features()`
- `classify_rtl()`

分類カテゴリ:

- `cpu`
- `datapath`
- `control`
- `timing`
- `bus`
- `memory`
- `peripheral`
- `mixed`（結果フラグ）

結果に含める情報:

- `primary_type`
- カテゴリ別スコア
- `mixed`
- `evidence`
- `features`
- `recommended_scenario`
- `recommended_checks`
- `unknowns`

分類は機能正しさの証明ではなく、後続の観測方針を選ぶためのものとした。

### C3

CLI:

```powershell
python -m rtlsim classify examples\alu.sv
python -m rtlsim classify ..\third_party\picorv32\picorv32.v --json
```

コミット:

```text
3836d30 rtl_lite_sim: expose RTL classifier through classify CLI
```

### C4/C5

追加:

- `recommend_scenario_template()`
- `--template`
- `waveform_events.py`
- `extract_pulses()`
- `extract_windows()`
- `extract_transactions()`
- `extract_latency()`
- `extract_events_for_classification()`

イベント中間表現:

- パルス
- High区間
- valid-ready transaction
- 入力validから出力validまでのlatency

また、`run_scenario_file()`とCLIの`run`を複数RTLファイル対応にした。RTLは指定順に連結してparseする。

コミット:

```text
11cb147 rtl_lite_sim: support multi-file RTL, scenario templates, and waveform events
```

### classifyで発見した分類ルール問題

- `serial_in`をperipheralと誤分類したため、`serial`キーワードをperipheral候補から除外
- 複数モジュール時にトップを選べなかったため、`top`、`picorv32`、単一モジュール、インスタンスされていない最上位モジュールの順で選択
- 階層制御系のinstance countを補助根拠として加点

## 9. 使用者向け資料とwaveform_viewer

### 使用者向けガイド

内部設計資料と操作手順を分離するため、次を追加した。

- `docs/user_guide.md`

内容:

- セットアップ
- 単一/複数RTLファイル実行
- 波形出力
- GUI viewer起動
- classify
- シナリオ記述
- PicoRV32実行
- 結果判定

コミット:

```text
e21d21c rtl_lite_sim: add user guide for simulation and waveform workflows
```

### waveform_viewer

`waveform_viewer`は別途開発していたGUI波形表示ツールである。後からユーザー方針により、ルート直下から`rtl_lite_sim/waveform_viewer/`配下へ移動した。

対応:

- VCD
- ASCII波形
- Tkinter GUI
- VCD/TXT parser
- 信号表示、ズーム、カーソル等

追加でfixtureとして次を追跡した。

- `rtl_lite_sim/waveform.vcd`
- `rtl_lite_sim/waveform.txt`

移動後の確認:

- viewer単体テスト: 5 tests OK
- fixture VCDの読み込み: `clk`, `count`, `enable`, `rst`の4信号
- `waveform_viewer`を`rtl_lite_sim`配下からimport可能

コミット:

```text
30b7c27 rtl_lite_sim: move waveform_viewer under project and track sample waveforms
```

注意:

- `third_party/`は外部cloneであり、リポジトリの管理対象外
- `*.vcd`は通常生成物としてignoreするが、`rtl_lite_sim/waveform.vcd`だけfixture例外
- `waveform_viewer`のGUI実行は表示環境が必要。parser/unit testとimport確認は済み

## 10. 主要コミット一覧

```text
8f47236 phase1: comb-only RTL simulator
16d7de7 phase2: always_ff registers and sequential behavior
3b6dfc7 phase3: module hierarchy via flattening
c5546d4 phase4: waveform JSON and AI-facing API
f18f6c2 phase5: scenario schema and literal parser
f179fd4 phase6: scenario runner
f72f5dc phase7: CLI run
95274b6 phase8: VCD/ASCII waveform export
2107004: pyproject.toml editable install
778f7f8: sample RTL suite and manifest
3b567b0: PicoRV32 regs milestone
ddcf149: constant-folded parameter expressions/memory ranges
f6d5399: generate-if pruning
11ddcdb: always-star/blocking assignment
a4d77ca: procedural for loops
0e43dd5: richer lvalues
a559cec: reduction operators
63d71a5: concat lvalues and signed casts
80282f7: full PicoRV32 parse/reset smoke
782157b: PicoRV32 memory-response scenario
d18effe: classify roadmap
30b7c27: move waveform_viewer under rtl_lite_sim
 a212488: static classifier
3836d30: classify CLI
11cb147: multi-file RTL, templates, waveform events
e21d21c: user guide
```

※表示上の空白は可読性のためのもの。実際のcommit hashは`git log`で確認する。

## 11. 検証結果の集約

現時点で通過している主なテスト:

```text
All phase1 tests passed.
All phase2 tests passed.
All phase3 tests passed.
All phase4 tests passed.
All phase5 tests passed.
All phase6 tests passed.
All phase7 tests passed.
All phase8 tests passed.
All example-suite tests passed.
All PicoRV32 regs case tests passed.
All Verilog always-comb tests passed.
All classify tests passed.
All classify CLI tests passed.
All C4/C5 tests passed.
waveform_viewer unittest: 5 tests OK
```

PicoRV32については、次のレベルまで確認済みである。

1. `picorv32_regs`抽出RTLのシミュレーション
2. フル`picorv32.v`のparse/load
3. reset smoke
4. 簡易メモリ応答による80サイクル実行
5. 30 memory transactions/5 writes/`trap=0`
6. VCD/ASCII出力
7. `waveform_viewer`によるVCD読み込み

まだIcarus Verilog/Verilatorとのゴールデン比較は実施していない。環境確認時点では`iverilog`、`verilator`、`yosys`がPATH上に無く、WSLも利用できなかった。

## 12. 現在の制限

### シミュレータ

- 2値モデル。X/Zは0へ縮退
- 厳密なSystemVerilog型/幅/符号意味論ではない
- イベント駆動/デルタサイクルなし
- 基本的に単一クロック前提
- package/import/interfaceなど未対応
- 関数、複雑なtask、シミュレーションシステムタスク未対応または縮退
- プリプロセッサは簡易実装
- 大規模RTLの評価順は近似を含む

### classify

- ルールベースであり、学習モデルではない
- 信号名・構造特徴に依存する
- 混合設計では主分類が設計全体を完全に表さない
- 分類結果は機能正しさを保証しない
- parse失敗時の完全な`status=partial`フォールバックは未実装

### 波形イベント

- 差分波形から抽出できるイベントに限定
- valid/readyや信号名に依存する一般化された抽出
- 複雑なプロトコルや履歴依存のイベントは未対応

## 13. 申し送り事項

### 次に優先する候補

1. C5のイベント中間JSONをMarkdown/Mermaidタイミングチャートへ変換
2. PicoRV32のメモリ内容を明示的にチェックする長い命令トレース
3. データパス向けvalid/readyサンプルRTLを追加し、固定レイテンシ/スループット抽出を検証
4. 制御系向けstart/busy/done、pulse/windowサンプルRTLを追加
5. Icarus VerilogまたはVerilatorとのゴールデン比較
6. parse失敗時の部分分類と診断情報
7. 複数クロックドメインまたは4値/X伝播の要否を再評価

### 仕様書生成へつなぐ場合

推奨パイプライン:

```text
classify
  -> recommended scenario/template
  -> scenario execution
  -> waveform
  -> event extraction
  -> assertions/quality checks
  -> timing chart/intermediate JSON
  -> Markdown/Mermaid design specification
```

分類・波形・イベントは、仕様書内の断定の根拠としてそのまま扱わず、次の3段階に分ける。

- **観測事実**: 何サイクル目にどの信号がどうなったか
- **解釈**: その信号列をどのプロトコル/状態として読んだか
- **仕様候補**: 複数シナリオで再現し、設計仕様として提案する文章

### git運用

- フェーズ単位でコミットする方針は有効だった
- OneDrive同期フォルダでは`git gc --auto`がファイルロックで対話プロンプトを出すことがある
- 既に`git config gc.auto 0`を設定しているため、今後の自動gc発生は抑制される
- 外部cloneや別開発ファイルを不用意にコミットしない
- コミット前に`git status --short`、コミット後に`git log --oneline`を確認する

## 14. 現在の到達点の要約

この開発は、単純な`assign`評価器から始まり、次の状態まで進んだ。

```text
合成可能RTLサブセット
  -> 順序回路
  -> 階層/パラメータ
  -> シナリオ駆動
  -> CLI
  -> JSON/VCD/ASCII波形
  -> PicoRV32 parse/load/reset/memory smoke
  -> RTL分類
  -> シナリオ雛形
  -> 波形イベント抽出
  -> 複数RTLファイル入力
  -> 使用者向けガイド
```

現時点での`rtl_lite_sim`は、「RTLを実行して波形を見る」だけでなく、「RTLを分類し、適切な観測方法を選び、イベント化された観測結果をAIエージェントへ渡す」ための基盤になっている。次の価値は、イベント中間表現を仕様書・タイミングチャートへ変換することである。
