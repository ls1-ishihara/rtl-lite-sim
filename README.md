# rtl_lite_sim

AIエージェントがRTL挙動を解析できるようにするための、軽量・自作RTLシミュレータ（開発中）。
設計方針・決定事項は [docs/design.md](docs/design.md) を参照。

## 現状（フェーズ1）

- 対象: 単一モジュール・`assign`のみの組み合わせ回路
- 信号値: 0/1の2値のみ（X/Z非対応）
- テストベンチ役: Python側の `Simulator` API から信号を駆動・観測する

## セットアップ

```powershell
pip install -r requirements.txt
```

## 使い方

```python
from rtlsim import Simulator

sim = Simulator()
sim.load(open("examples/mux2.sv", encoding="utf-8").read())
sim.set("sel", 1)
sim.set("a", 0b1010)
sim.set("b", 0b0101)
result = sim.eval()
print(result["y"])  # -> 10
```

## テスト実行

```powershell
python tests/test_phase1_comb.py
```
