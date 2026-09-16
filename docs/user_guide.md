# rtl_lite_sim 使用者向け簡単ガイド

## 1. できること

`rtl_lite_sim`は、RTLとシナリオファイルを使って次の操作を行う軽量RTLシミュレータです。

- RTLのシミュレーション実行
- 入力信号の駆動と期待値チェック
- JSON/VCD/ASCII形式の波形出力
- RTLの種別（CPU、データパス、制御系など）の分類
- 波形からパルス、トランザクション、レイテンシの抽出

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

## 9. PicoRV32を試す

PicoRV32を取得済みの場合、簡易メモリ応答シナリオを実行できます。

```powershell
.venv\Scripts\python.exe -m rtlsim run `
    ..\third_party\picorv32\picorv32.v `
    external_cases\picorv32\picorv32_ez_memory.json `
    --vcd external_cases\picorv32\picorv32_ez_memory.vcd `
    --ascii external_cases\picorv32\picorv32_ez_memory.txt
```

## 10. 結果の見方

- `PASSED`: シナリオ内の期待値チェックがすべて成功
- `FAILED`: 1つ以上の期待値チェックが失敗
- `[OK]`: 個別チェック成功
- `[NG]`: 個別チェック失敗
- 終了コード`0`: 成功
- 終了コード`1`: 失敗

分類や波形は解析の手がかりです。重要なRTLについては、期待値を増やしたシナリオや既存シミュレータとの比較も行ってください。
