# classify機能 開発ロードマップ

## 目的

`classify`機能は、与えられたRTLをCPU系・データパス系・制御/タイミング系・バス/ブリッジ系・メモリ/FIFO系・混合系などに分類し、後続のシナリオ生成・波形解析・設計仕様ドキュメント生成の進め方を選ぶための事前トリアージである。

分類結果は「絶対に正しい単一ラベル」ではなく、信頼度付きの複数ラベルと根拠を返す。大規模SoCや画像処理パイプラインのような混合設計では、primary typeとsecondary typesを分けて扱う。

## 入力と出力

### 入力

- RTLソース（1ファイルまたは複数ファイルを連結した文字列）
- 任意のトップモジュール名
- 任意のヒント（例: `domain=image`, `protocol=valid_ready`, `known_clock=clk`）

### 出力

```json
{
  "top": "picorv32",
  "primary_type": "cpu",
  "scores": {
    "cpu": 0.86,
    "bus": 0.62,
    "control": 0.41,
    "datapath": 0.28,
    "memory": 0.22,
    "peripheral": 0.12,
    "mixed": 0.70
  },
  "evidence": [
    "module name contains 'picorv32'",
    "ports include mem_valid/mem_ready/mem_addr/mem_rdata",
    "internal signals include instr/opcode/pc/regfile/trap"
  ],
  "recommended_scenario": "memory_model",
  "recommended_checks": ["memory_transaction_trace", "trap_stability", "ifetch_sequence"],
  "unknowns": ["instruction-level correctness is not checked by classification"]
}
```

## 分類カテゴリ

| カテゴリ | 主な特徴 | 推奨シナリオ |
|---|---|---|
| `cpu` | `pc`, `instr`, `opcode`, `rs1/rs2/rd`, `trap`, `irq`, メモリバス | `memory_model` |
| `datapath` | 幅広データ、演算子多数、`in_data/out_data`, `valid`, pipeline stage | `vector_stream` |
| `control` | `state`, `next_state`, `start`, `busy`, `done`, `enable`, カウンタ | `pulse/window/sequence_check` |
| `timing` | `hsync`, `vsync`, `frame`, `line`, `de`, 周期的パルス/窓 | `pulse/window/counter_relation_check` |
| `bus` | AXI/APB/AHB/Wishbone/valid-ready系の信号群 | `bus_transaction_trace` |
| `memory` | メモリ配列、FIFO、`wr_ptr/rd_ptr`, `empty/full`, regfile | `read_write_sequence` |
| `peripheral` | UART/SPI/I2C/PWM/GPIO等のドメイン固有ポート | `protocol_specific` |
| `mixed` | 複数カテゴリの強い特徴が同時にある | サブモジュール単位へ分解 |

## 特徴抽出方針

### 静的特徴

- ファイル名・モジュール名のキーワード
- ポート名、内部信号名、階層インスタンス名
- 信号幅分布（1bit制御信号、8/16/32/64bitデータ信号、メモリ配列）
- 演算子カウント（算術、比較、ビット演算、reduction、shift、concat）
- 手続き構造カウント（`always_ff`, `always @*`, `case`, `if`, `for`）
- メモリ/配列、FIFOポインタ、カウンタ、state信号の有無
- プロトコル信号セット（valid/ready、AXI、Wishbone、PicoRV32 native memoryなど）

### 動的特徴（将来）

- reset smoke後の出力活動量
- valid/readyトランザクションの有無
- start/busy/doneシーケンスの有無
- 入力validから出力validまでのレイテンシ
- 周期パルス/窓信号の検出

最初の実装は静的特徴のみで開始し、波形イベント抽出が整った段階で動的特徴を加える。

## スコアリング方針

初期版は機械学習ではなく、ルールベースの重み付きスコアで実装する。理由は、根拠を説明しやすく、AIエージェントが誤分類を修正しやすいからである。

- 各カテゴリに対して0.0〜1.0のスコアを算出する
- しきい値例:
  - `>= 0.70`: strong evidence
  - `0.40〜0.70`: secondary evidence
  - `< 0.40`: weak evidence
- primary typeは最高スコア。ただし2カテゴリ以上が0.65を超えた場合は`mixed=true`
- evidenceはスコア加点の上位理由を自然言語/JSONで保持する

## フェーズ計画

### Phase C1: 静的feature extractor（完了）

成果物:

- `src/rtlsim/classify.py`
- `FeatureSummary` dataclass
- `extract_features(source, top=None)` API

実装内容:

- `parse_source`後の`Module`からポート・ネット・メモリ・パラメータ・always/assign数を集計
- 式ASTと手続きASTを走査し、演算子・case/if/for・lvalue種別をカウント
- 信号名キーワードの出現数を分類用特徴として抽出

テスト:

- `tests/test_classify.py`で既存サンプル`counter`, `alu`, `shift_register`, `top_dual_counter`,
  `picorv32`のfeature snapshotを確認

### Phase C2: rule-based classifier（完了）

成果物:

- `classify_rtl(source, top=None) -> ClassificationResult`
- `ClassificationResult.to_dict()`

実装内容:

- CPU/データパス/制御/タイミング/バス/メモリ/FIFO/混合のスコアリング
- evidence/unknowns/recommended_scenario/recommended_checksを生成
- `mixed`判定を導入

テスト:

- `picorv32.v`は`cpu` + `bus` + `mixed`
- `alu.sv`は`datapath`
- `counter.sv`は`control`
- `shift_register.sv`は`datapath` + `control`
- `top_dual_counter.sv`は`control`（hierarchical control evidence付き）

実装済みの分類結果は、`primary_type`、カテゴリ別`0.0〜1.0`スコア、`mixed`、`evidence`、
`features`、`recommended_scenario`、`recommended_checks`、`unknowns`を持つ。
分類対象のトップは、明示指定、`top`、`picorv32`、単一モジュール、インスタンスされていない
最上位モジュールの順で自動決定する。

### Phase C3: CLI/API公開（完了）

成果物:

- `python -m rtlsim classify <rtl> [--top TOP] [--json]`
- `rtlsim.classify_rtl`を`__init__.py`からexport

実装内容:

- 標準出力に人間向けサマリ
- `--json`指定時は構造化JSONを出力
- parseできない場合も、可能なら簡易テキスト特徴（module/port名抽出）へフォールバックし、`status=partial`で返す

実装済みのCLIは、デフォルトで人間向けサマリ、`--json`で構造化分類結果を標準出力へ出す。
分類に必要なRTLが存在しない場合は非0終了となる。未対応構文への`status=partial`フォールバックは
次の診断改善フェーズで追加する。

テスト:

- CLI smoke test
- JSON出力のschema-ish検証

### Phase C4: シナリオテンプレート連携（完了）

成果物:

- `recommend_scenario_template(classification)`
- `python -m rtlsim classify ... --template`

実装内容:

- `cpu` → `memory_model`
- `datapath` → `vector_stream`
- `control/timing` → `pulse/window/sequence_check`
- `bus` → `bus_transaction_trace`
- `memory/fifo` → `read_write_sequence`

テスト:

- 分類結果ごとの推奨テンプレートが期待どおりか確認

雛形は完成済みテストではなく、AIエージェント/人間が具体的な信号値・命令・期待値を埋めるための開始点である。

### Phase C5: 波形イベント抽出との統合（完了）

成果物:

- 分類結果に基づいて、どのイベント抽出器を走らせるかを選択
- 仕様生成用の中間JSONレポート

実装内容:

- CPU: memory transaction / ifetch / load / store
- データパス: input/output transaction, latency, throughput
- 制御/タイミング: pulse/window/sequence/counter relation
- バス: valid-ready/AXI/Wishbone transaction

テスト:

- PicoRV32 memory_model波形からCPUイベント抽出
- valid-readyデータパスサンプルからレイテンシ抽出
- timing controllerサンプルからpulse/window抽出

`src/rtlsim/waveform_events.py`で差分波形から`pulses`、`windows`、valid-readyの`transactions`、
valid信号対の`latencies`を抽出する。`extract_events_for_classification(classification, waveform)`は
分類結果に応じて適切な抽出器を選択する。

### 複数RTLファイル入力（完了）

`run_scenario_file`はRTLパスの単一値またはパス列を受け、順序を保って連結してからparseする。
CLIの`run`でもRTLパスを複数指定できる。最後の位置引数は従来どおりシナリオJSONとして解釈する。

```powershell
python -m rtlsim run rtl/package_defs.sv rtl/datapath.sv rtl/top.sv scenario.json --top top
```

## CLI出力案

人間向け:

```text
primary_type: cpu (0.86)
secondary: bus (0.62), mixed (0.70)
recommended_scenario: memory_model
recommended_checks: memory_transaction_trace, trap_stability, ifetch_sequence

evidence:
- module name contains 'picorv32'
- ports include mem_valid/mem_ready/mem_addr/mem_rdata
- internal signals include instr/opcode/pc/regfile/trap
```

JSON向け:

```json
{
  "status": "ok",
  "top": "picorv32",
  "primary_type": "cpu",
  "scores": {"cpu": 0.86, "bus": 0.62},
  "mixed": true,
  "evidence": [],
  "features": {},
  "recommended_scenario": "memory_model",
  "recommended_checks": []
}
```

## 品質基準

- 分類根拠を必ず出す。スコアだけの出力は禁止
- 誤分類しても次の一手を誤らないよう、複数ラベルとunknownsを返す
- parse失敗時も可能な範囲で`partial`分類を返す
- 既存サンプルRTLとPicoRV32を固定テストに含める
- 分類結果は仕様生成の断定根拠ではなく、シナリオ選択と観測方針の根拠として扱う

## 実装上の注意

- 初期版はルールベースで十分。モデル/機械学習は不要
- 信号名キーワードに過度に依存せず、ポート束・演算子比率・メモリ/状態/手続き構造も見る
- SoCトップや画像パイプラインは`mixed`になって自然。無理に単一分類しない
- 分類結果の安定性を保つため、スコア計算式と重みはテストで固定する
- 将来、ユーザーがドメインヒントを与えられるようにする（例: `--hint domain=image`）

## 次の実装着手点

最初のPR/コミット単位はPhase C1+C2の最小版にする。

1. `src/rtlsim/classify.py`を追加
2. `counter/alu/shift_register/top_dual_counter/picorv32`の分類テストを追加
3. `python -m rtlsim classify`はC3で実装済み。次はC4のシナリオテンプレート連携へ進む

これにより、分類器の核を小さく作れた。次はC3（CLI/API公開）として
`python -m rtlsim classify <rtl>`を追加し、その後C4/C5のシナリオテンプレート・波形イベント連携へ進む。
