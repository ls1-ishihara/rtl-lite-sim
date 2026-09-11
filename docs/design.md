# rtl_lite_sim 設計ドキュメント

## 目的
AIエージェントがRTL（合成可能なSystemVerilogサブセット）の挙動を解析できるようにするための、
軽量・自作RTLシミュレータ。テストベンチ役はSystemVerilogではなく、AIエージェント/Python側が
Simulator APIを直接呼び出す形で担う（`$fopen`/`task`等の非合成記述はDUT側でサポートしない）。

## 確定した方針（2026-09-11時点）

| 項目 | 決定内容 |
|---|---|
| シミュレーションモデル | サイクルベース（クロック同期）。任意タイミングの `#delay` は非対応 |
| 対象HDLサブセット | 合成可能な記述のみ。`module`, `input/output`, `logic/wire`, `assign`,
  `always_comb`, `always_ff`, `if/case`, 四則・論理・ビット演算、連結・複製、三項演算子 |
| 非対応（初期） | `task`, `function`, `$fopen` 等のシミュレーション専用構文, `generate`, インターフェース |
| 信号値の表現 | **0/1の2値のみ**。X/Z（不定・ハイインピーダンス）は扱わない（将来拡張時に再検討） |
| クロックドメイン | 初期は**単一クロック**のみ対応。複数クロックドメインは将来拡張 |
| テストベンチ | SystemVerilogではなく、Python側のSimulator APIから信号を駆動・観測する |
| パーサー実装 | [lark](https://github.com/lark-parser/lark) を採用（LALRモード）。文法ファイルを分離し、
  Transformerで機械的にASTへ変換できるため、サブセットの段階的拡張がしやすい |
| 実装言語 | Python |

## アーキテクチャ

```
HDLソース(.sv) --Lexer/Parser(lark)--> Tree --Transformer--> AST
  --Elaboration--> 信号グラフ(IR) --評価器(トポロジカルソート)--> 波形バッファ
  --エクスポータ--> JSON / 簡易テキスト波形
```

- **Parser**: `src/rtlsim/grammar.lark` に文法を定義し、`src/rtlsim/parser.py` の
  `HdlTransformer` でAST（`src/rtlsim/ast_nodes.py` のdataclass群）へ変換する。
- **Elaboration**: 単一モジュールの信号表・ドライバ表を構築する（フェーズ1は階層設計非対応）。
- **評価器**: 組み合わせ回路はトポロジカルソートで評価順を決定し不動点まで評価。
  順序回路（`always_ff`）はクロックエッジで次状態をコミットする（フェーズ2で対応）。
- **Simulator API**: `src/rtlsim/api.py` の `Simulator` クラスが
  `load(source)` / `set(signal, value)` / `eval()` / `tick(n)` / `get(signal)` を提供し、
  AIエージェントやPythonテストベンチから直接操作できるようにする。
- **波形出力**: サイクルごとの信号変化点のみを記録し、JSON形式でエクスポートする
  （例: `{"cycle": 3, "changes": {"data_valid": 1, "count": 5}}`）。

## 開発フェーズ

1. **フェーズ0**: スコープ・データ表現・API形式の確定（完了）
2. **フェーズ1**: 単一モジュール・`assign`のみの組み合わせ回路が解釈・評価できる（完了）
3. **フェーズ2**: `always_ff` によるレジスタ・同期リセットなど順序回路対応（完了）
4. **フェーズ3**: モジュール階層（インスタンス化・パラメータ）対応（完了）
5. **フェーズ4**: 波形JSON出力とAIエージェント向けAPIの整備（完了）
6. **フェーズ5**: 検証 — Icarus Verilog等の既存シミュレータとの結果突き合わせ
7. **フェーズ6（将来）**: 複数クロックドメイン、X/Z伝播などの拡張

### フェーズ2で確定した実装ルール
- 対応構文: `always_ff @(posedge/negedge clk) begin ... end`、`<=`（非ブロッキング代入）、
  `if/else`、`case/default`
- 評価モデル: 1回の `Simulator.tick()` = クロックの有効エッジ1回。まず現在の入力・レジスタ値で
  組み合わせ回路を評価し、その結果を使って全`always_ff`本体を実行して次状態を算出、
  最後に全レジスタへ同時コミットする（非ブロッキング代入のセマンティクスを再現）。
- 多重ドライバ検出: 同じ信号が`assign`と`always_ff`の両方、または複数の`always_ff`から
  駆動されている場合は `MultipleDriversError` を送出する。
- 非同期リセットは非対応（`if(rst)`によるクロック同期リセットのみ）。

### フェーズ3で確定した実装ルール
- 対応構文: `parameter NAME = 定数;`（モジュール本体内の宣言のみ、ヘッダ`#(...)`形式は非対応）、
  モジュールインスタンス化 `モジュール名 [#(.PARAM(値), ...)] インスタンス名 ( .port(接続先), ... );`
  （名前付きポート接続のみ、位置接続は非対応）
- 実装方式: 階層は評価器を拡張せず「フラット化」で対応する。インスタンス内部の信号名は
  `インスタンス名.信号名` にリネームし、ポート接続とパラメータは通常の`assign`文として
  親スコープとの間に追加する。これにより既存の単一モジュール向け評価器をそのまま再利用できる
  （`src/rtlsim/elaborate.py`）。
- `Simulator.load(source, top=...)`: ソース内に複数モジュールがある場合は`top`引数必須
  （`top`という名前のモジュールがあれば省略可、単一モジュールなら自動選択）。
- 既知の制限: ビット幅自体のパラメータ化（`input [WIDTH-1:0] x`等）は非対応。パラメータは
  定数式としてのみ使用可能。位置引数によるポート接続、モジュール自身の再帰インスタンス化は非対応。

### フェーズ4で確定した実装ルール
- 波形ログ: `Simulator.tick()`を呼ぶたびに、1クロック分の変化差分（前サイクルから
  値が変化した信号のみ）を`{"cycle": n, "changes": {信号名: 値}}`形式で記録する。
  `load()`直後の初期状態はcycle 0として記録される。`set()`/`eval()`（クロックを進めない組合せ回路の再評価）
  は波形ログには記録しない（粒度はクロックサイクル単位）。
- `Simulator.waveform()` / `export_waveform_json()`: 波形ログをPythonリスト or JSON文字列で取得できる。
- `Simulator.signal_info()`: 全信号の種別（input/output/net/register）とビット幅を返す。
  AIエージェントがテストベンチを自動生成する前の事前調査に使う。
- `Simulator.expect(name, value, message=None)`: 期待値との比較結果を
  `{"cycle", "signal", "expected", "actual", "passed"}`の構造化dictで返す。

## ディレクトリ構成

```
rtl_lite_sim/
  docs/
    design.md          本ドキュメント
  src/
    rtlsim/
      grammar.lark      対象HDLサブセットの文法定義
      ast_nodes.py       ASTのdataclass定義
      parser.py          lark Transformerによるパース処理
      evaluator.py        組み合わせ回路の評価器（トポロジカルソート）
      api.py               Simulator API（AIエージェント/テストベンチからの入口）
  examples/
    mux2.sv             フェーズ1の動作確認用サンプルRTL
  tests/
    test_phase1_comb.py フェーズ1の自動テスト
  requirements.txt
  README.md
```

## 未決事項・今後の検討ポイント
- ビット幅の型伝播ルール（SystemVerilog準拠 vs 簡略ルール）
- 未対応構文に遭遇した場合の挙動（エラー停止 or 警告して無視）
- 波形JSONのスキーマの最終形（フェーズ4で確定）
