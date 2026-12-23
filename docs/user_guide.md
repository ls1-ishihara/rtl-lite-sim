# rtl_lite_sim 使用者向け簡単ガイド

## 1. できること

`rtl_lite_sim`は、RTLとシナリオファイルを使って次の操作を行う軽量RTLシミュレータです。

- RTLのシミュレーション実行
- 入力信号の駆動と期待値チェック
- JSON/VCD/ASCII形式の波形出力
- RTLの種別（CPU、データパス、制御系など）の分類
- 波形からパルス、トランザクション、レイテンシの抽出
- RTLから第一階層ブロック図（SVG）を作図

## 2. 初回セットアップ

PowerShellで`rtl_lite_sim`ディレクトリへ移動して実行します。

```powershell
cd rtl_lite_sim
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e .
```

## 3. シミュレーションを実行する

### 単一RTLファイル

```powershell
.venv\Scripts\python.exe -m rtlsim run `
    examples\counter.sv `
    scenarios\counter_basic.json
```

### 複数RTLファイル

RTLファイルを依存関係の順に指定します。最後の引数はシナリオJSONです。

```powershell
.venv\Scripts\python.exe -m rtlsim run `
    rtl\datapath.sv rtl\controller.sv rtl\top.sv `
    scenarios\top.json --top top
```

複数モジュールが含まれる場合は、`--top`でトップモジュールを指定してください。

## 4. 波形を出力する

```powershell
.venv\Scripts\python.exe -m rtlsim run `
    examples\counter.sv `
    scenarios\counter_basic.json `
    --out waveform.json `
    --vcd waveform.vcd `
    --ascii waveform.txt
```

- `--out`: JSON波形
- `--vcd`: VCD波形（GTKWaveなどで表示可能）
- `--ascii`: テキスト波形

## 5. GUIで波形を確認する

同梱の`waveform_viewer`でVCDまたはASCII波形を開きます。

```powershell
.venv\Scripts\python.exe -m waveform_viewer waveform.vcd
.venv\Scripts\python.exe -m waveform_viewer waveform.txt
```

ファイルを指定せずに起動すると、GUI上でファイルを選択できます。

```powershell
.venv\Scripts\python.exe -m waveform_viewer
```

## 6. RTLの種別を確認する

```powershell
.venv\Scripts\python.exe -m rtlsim classify examples\alu.sv
```

AIエージェントなどから扱いやすいJSONで取得する場合:

```powershell
.venv\Scripts\python.exe -m rtlsim classify examples\alu.sv --json
```

推奨シナリオの雛形を取得する場合:

```powershell
.venv\Scripts\python.exe -m rtlsim classify examples\alu.sv --template
```

分類結果はRTLの機能的な正しさを証明するものではありません。シナリオ作成や確認方法を選ぶための参考情報です。

## 7. シナリオの基本

シナリオはJSONで作成します。

```json
{
  "top": "counter",
  "steps": [
    { "set": { "rst": 1, "enable": 0 } },
    { "tick": 1 },
    { "expect": { "signal": "count", "value": 0 } },
    { "set": { "rst": 0, "enable": 1 } },
    { "tick": 3 },
    { "expect": { "signal": "count", "value": 3 } }
  ]
}
```

主なステップ:

- `set`: 入力信号を設定
- `tick`: クロックを進める
- `expect`: 信号を1つ確認
- `expect_all`: 複数信号を確認
- `table`: サイクルごとの入力表を実行
- `memory_model`: CPU向けの簡易メモリ応答

値は10進整数のほか、`4'b1010`、`0x1A`、`0b1010`などで指定できます。

## 8. サンプルをまとめて実行する

```powershell
.venv\Scripts\python.exe -m rtlsim suite scenarios\manifest.json
```

全サンプルが`PASSED`になれば、基本的な動作確認は完了です。

## 9. ブロック図を作図する

`diagram`は、RTLから1モジュール分の第一階層ブロック図をSVGで作図します。外部ツールは不要です。

```powershell
.venv\Scripts\python.exe -m rtlsim diagram examples\top_dual_counter.sv --out top_dual_counter.svg
```

```text
module: top_dual_counter  style: ortho
blocks: 5  edges: 5  size: 1167x491
bends: total=0 max=0  straight_edges=5  crossings=0  overlaps=0  through_blocks=0
diagram written to top_dual_counter.svg
```

### 図に描かれるもの

- ブロック:
  - `--top`モジュール直下のインスタンス
  - グルー論理: `assign`/`always`のうち、信号の読み書きでつながる文をまとめたもの
  - 入力ポート群（左端）と出力ポート群（右端）
- エッジ:
  - 「信号を書くブロック → その信号を読むブロック」を1本に束ねたもの。
  - 番号・ビット幅の合計・信号名が、図の中の凡例に載る。
  - 右から左へ戻る接続は破線で描く。
- `clk`/`resetn`は全ブロックへ配られるため、図から省き、表題の下に注記します。
- 配線は既定で直交配線です。水平・垂直の線分だけで描き、曲がりは1本あたり0回（直線）か2回です。

### オプション

| オプション | 内容 |
|---|---|
| `rtl...` | RTLファイル（複数可）。連結して解析します |
| `--top NAME` | 作図するモジュール。省略時は、`top`という名前のモジュール、モジュールが1つならそれ、どこからもインスタンスされないモジュールが1つならそれ、の順で決めます |
| `--out FILE` | SVGの出力先（必須） |
| `--param NAME=VALUE` | トップのパラメータ上書き（`#(...)`相当）。複数指定でき、`1'b1`のような書き方も使えます |
| `--style ortho\|curved` | `ortho`は直交配線（既定）。`curved`は直交化の後処理を掛けない曲線版です |
| `--config FILE` | 作図設定のJSON（後述） |
| `--graph-json FILE` | ブロック・エッジ・根拠の`ファイル:行`・経路の統計・補完後の設定をJSONで出力します |

標準出力の`bends`行の意味:

- `total`: 曲がりの総数
- `max`: 1本あたりの最大の曲がり数
- `straight_edges`: 直線のエッジの数
- `crossings`: 線どうしの交差
- `overlaps`: 線の重なり
- `through_blocks`: ブロックを貫通する線

入力に誤りがある場合（解析できない、`--top`や`--param`の名前が無いなど）は、`error: ...`を表示し、終了コード1で終わります。

PicoSoCの第一階層（4ファイル）とPicoRV32コア（パラメータ上書き）の例:

```powershell
.venv\Scripts\python.exe -m rtlsim diagram ..\third_party\picorv32\picosoc\picosoc.v ..\third_party\picorv32\picorv32.v `
    ..\third_party\picorv32\picosoc\spimemio.v ..\third_party\picorv32\picosoc\simpleuart.v --top picosoc --out picosoc.svg
.venv\Scripts\python.exe -m rtlsim diagram ..\third_party\picorv32\picorv32.v --top picorv32 `
    --param ENABLE_MUL=1 --param ENABLE_DIV=1 --out picorv32.svg
```

`picorv32.v`には`picorv32_axi`などのラッパーも入っています。そのため`--top picorv32`を省くとトップを決められず、候補を表示して終わります。

### 作図設定（`--config`）

設定は省略できます。省略した場合、ポートは「その他ポート（入力）／（出力）」にまとまり、ブロック名はインスタンス名か「グルー論理: 信号名…」になります。名前やまとめ方を変えたいときに、必要なキーだけを書きます。

```json
{
  "title": "PicoSoC 第一階層",
  "port_groups": [
    {"key": "flash", "label": "SPI Flash", "prefixes": ["flash_"]},
    {"key": "ser", "label": "UART", "prefixes": ["ser_"]},
    {"key": "iomem", "label": "I/Oメモリ", "prefixes": ["iomem_"]}
  ],
  "instance_titles": {"cpu": "CPU（PicoRV32）", "memory": "内蔵SRAM"},
  "cluster_titles": {"mem_ready": "システムバス制御"}
}
```

| キー | 既定 | 内容 |
|---|---|---|
| `title` | `<モジュール名> 第一階層ブロック図（RTL から自動生成）` | 図の表題 |
| `boundary_label` | モジュール名 | モジュール境界の枠に付けるラベル |
| `header_notes` | 省いた`global_signals`の注記 | 表題の下に並べる注記（文字列の配列） |
| `global_signals` | `["clk", "resetn"]` | 図から省く信号 |
| `port_groups` | `[]` | `[{"key", "label", "prefixes"}]`。名前が`prefixes`のどれかで始まるポートを1ブロックにまとめます（先に書いたものが優先）。入力と出力は別のブロックになります |
| `instance_titles` / `instance_extra` | インスタンス名 / なし | `{インスタンス名: ブロック名}` / `{インスタンス名: [説明行, ...]}` |
| `cluster_titles` / `cluster_gloss` | `グルー論理: 信号名…` / なし | `{信号名: ブロック名または説明}`。その信号を書くグルー論理のブロックに付きます |
| `mode` | `"instances+glue"` | `"sections"`にすると、グルー論理を自動でまとめる代わりに、ソース中の節見出しで文を分けます（下記） |
| `sections` | `[]` | `[[行, 見出し], [行, 見出し, 説明], ...]`または`"auto"`。各行以降の文がその見出しのブロックに入ります |
| `section_file` | 文のあるファイルが1つならそれ | `sections`の行番号が指すファイル。RTL引数とは、パス・ファイル名・パス末尾の一致で対応付けます |
| `section_gloss` | `{}` | `{見出し: 説明}`。`sections`で説明を省いた見出しに付きます |
| `prefix_rules` | `[]` | `[{"key", "title", "prefixes", "gloss"}]`。書く信号の過半がこの接頭辞で始まる文は、節より優先してこのブロックに入ります |
| `header_title` / `header_gloss` | `モジュール冒頭` / 書く信号の一覧 | 最初の見出しより前の文を入れるブロックの名前と説明 |
| `order_hint` | なし | 同じ列の中で上に置くブロックの順。ブロックID（`in:<key>`、`out:<key>`、`inst:<名前>`、`glue:<番号>`、`sec:<見出し>`、`sec:header`、`rule:<key>`）か、種類（`kind:instance`など）を並べます。IDは`--graph-json`の`blocks`で確認できます |
| `legend_max_items` | `14` | 凡例で1本のエッジに並べる信号名の数の上限 |

PicoRV32コアのように子インスタンスが無く、1モジュールにまとめて書かれたRTLは、そのままでは数ブロックにしか分かれません。`sections`に`"auto"`を指定すると、モジュール本体の中で前後が空行になっている単独行のコメント（`// Memory Interface`のように英大文字で始まるもの）を節見出しとして使います。

```powershell
'{"mode": "sections", "sections": "auto"}' | Set-Content -Encoding ascii core_cfg.json
.venv\Scripts\python.exe -m rtlsim diagram ..\third_party\picorv32\picorv32.v --top picorv32 `
    --config core_cfg.json --out picorv32_sections.svg
```

```text
module: picorv32  style: ortho
blocks: 7  edges: 14  size: 2121x716
bends: total=2 max=2  straight_edges=13  crossings=1  overlaps=0  through_blocks=0
diagram written to picorv32_sections.svg
```

全キーを使った設定の例は、[ブロック図作図の試行記録](../rtl_lite_sim/external_cases/picorv32/block_diagram_trial_20261209/REPORT.md) の `results/cli/*.json` にあります。

注意:

- 作図できるのは、シミュレーションと同じ文法で解析できるRTLだけです。ラベル付きの`generate`ブロック（`begin : name`）などは解析できません。
- 第二階層以下を描くには、`--top`に子モジュールを指定して実行し直します。

## 10. PicoRV32を試す

PicoRV32を取得済みの場合、簡易メモリ応答シナリオを実行できます。

```powershell
.venv\Scripts\python.exe -m rtlsim run `
    ..\third_party\picorv32\picorv32.v `
    rtl_lite_sim\external_cases\picorv32\picorv32_ez_memory.json `
    --vcd rtl_lite_sim\external_cases\picorv32\picorv32_ez_memory.vcd `
    --ascii rtl_lite_sim\external_cases\picorv32\picorv32_ez_memory.txt
```

## 11. 結果の見方

- `PASSED`: シナリオ内の期待値チェックがすべて成功
- `FAILED`: 1つ以上の期待値チェックが失敗
- `[OK]`: 個別チェック成功
- `[NG]`: 個別チェック失敗
- 終了コード`0`: 成功
- 終了コード`1`: 失敗

分類や波形は解析の手がかりです。重要なRTLについては、期待値を増やしたシナリオや既存シミュレータとの比較も行ってください。
