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
- 信号値: 0/1の2値のみ（X/Z非対応）
- 刺激シナリオ（JSON）と`Simulator` APIによるテストベンチ駆動
- CLI一発実行（RTL＋シナリオ→チェック結果・波形JSON/VCD/ASCII波形）
- `classify_rtl()`によるRTL種別の静的分類、根拠、推奨シナリオの取得（C1/C2実装済み）
- 分類結果からのシナリオ雛形生成（C4）、波形イベント抽出（C5）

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
events = extract_events_for_classification(classification, waveform)
```

刺激シナリオのスキーマ（`set`/`tick`/`expect`/`expect_all`/`table`）は
[docs/design.md](docs/design.md)の「フェーズ5で確定した刺激シナリオスキーマ」を参照。
サンプルは [scenarios/](scenarios) 以下。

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

PicoRV32フルコアはまだ未対応構文が残るため未実行。ただし、PicoRV32内の実モジュール
`picorv32_regs`を抽出したケースは実行・波形取得まで確認済み。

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
```


