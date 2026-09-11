# rtl_lite_sim

AIエージェントがRTL挙動を解析できるようにするための、軽量・自作RTLシミュレータ。
設計方針・決定事項は [docs/design.md](docs/design.md) を参照。

## 現状（フェーズ4まで完了）

- 組み合わせ回路（`assign`）、順序回路（`always_ff`・レジスタ・同期リセット・`if`/`case`）、
  モジュール階層（インスタンス化・パラメータ）に対応
- 信号値: 0/1の2値のみ（X/Z非対応）
- テストベンチ役: Python側の `Simulator` API から信号を駆動・観測する
- 波形ログ（サイクルごとの変化差分）をJSON/Pythonリストで取得可能
- `signal_info()` / `expect()` でAIエージェントによる自動テストベンチ生成・判定を支援

## セットアップ

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## 使い方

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
```

階層設計の例（`top` を明示指定）:

```python
sim.load(open("examples/top_and3.sv", encoding="utf-8").read(), top="top_and3")
```

## テスト実行

```powershell
.venv\Scripts\python.exe tests\test_phase1_comb.py
.venv\Scripts\python.exe tests\test_phase2_seq.py
.venv\Scripts\python.exe tests\test_phase3_hierarchy.py
.venv\Scripts\python.exe tests\test_phase4_waveform.py
```

