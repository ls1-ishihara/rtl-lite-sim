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
6. **フェーズ5**: 刺激シナリオスキーマの確定とパーサ/サンプル実装（完了）
7. **フェーズ6**: シナリオランナー実装（RTL+シナリオ→実行結果）（完了）
8. **フェーズ7**: CLI化（RTL+シナリオファイルを与えて一発実行）（完了）
9. **フェーズ8**: 波形の可視化（VCDエクスポート・ASCII波形表示）（完了）
10. **フェーズ9（今後）**: 検証 — Icarus Verilog等の既存シミュレータとの結果突き合わせ
11. **フェーズ10（将来）**: 複数クロックドメイン、X/Z伝播などの拡張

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

### フェーズ5で確定した刺激シナリオスキーマ
AIエージェント/人間が「RTL＋付随情報」だけでシミュレーションを実行できるよう、刺激・チェックを
宣言的なJSONで表現する。既存の`Simulator` API（`set`/`tick`/`expect`）と1対1対応させることで、
変換ロジックを最小限に抑える。

- **形式**: JSON。トップレベルは `{"top": str(省略可), "description": str(省略可), "steps": [...]}`。
  `top`省略時は`Simulator.load`と同じ自動決定規則（`top`という名前のモジュールがあれば採用、
  単一モジュールなら自動選択、それ以外はエラー）に従う。
- **ベースはステップ列方式**（表方式は不採用）。理由: `Simulator` APIに1:1対応でき、
  スパースな制御信号（リセットの変化点だけ書く等）や、クロックを進めない途中確認を
  自然に表現できるため。密な刺激パターンを書きたい場合のみ、糖衣構文として`table`ステップを
  用意し表形式のメリットを部分的に取り込む。
- **ステップ種別**:
  - `{"set": {信号名: 値, ...}}` → `Simulator.set()`をまとめて呼ぶ
  - `{"tick": n}`（省略時1）→ `Simulator.tick(n)`
  - `{"expect": {"signal":, "value":, "message":(省略可)}}` → `Simulator.expect()`
  - `{"expect_all": [{"signal":, "value":}, ...]}` → 同時点で複数信号をまとめてチェック
  - `{"table": {"columns": [...], "rows": [[...], ...]}}` → 1行ごとに`set`→`tick(1)`へ展開する糖衣構文
  - `{"memory_model": {"cycles": N, "max_bytes": 1024, "words": {"0": "32'h..."}}}` →
    PicoRV32 native memory interface向けの簡易反応型メモリモデル。各サイクルで`mem_valid`/`mem_ready`を見て、
    `mem_addr`に応じた`mem_rdata`を返し、`mem_wstrb`付きストアは内部メモリへ反映する。
- **チェックの位置**: サイクル番号による分離参照はせず、手順列に**インライン**で埋め込む
  （編集時にサイクル番号がずれて壊れるのを避けるため）。
- **チェック値の表記**: JSON整数、または`0x1A`/`0b1010`/`4'b1010`のようなHDL互換の
  基数リテラル文字列の両方を許可する（`src/rtlsim/literals.py`の共通パーサーで解釈し、
  HDLソース内のリテラル表記と一貫性を保つ）。
- **暗黙のcomb再評価**: シナリオランナーは`expect`/`expect_all`の直前に必ず`Simulator.eval()`を
  呼び、`set`直後でも最新の組み合わせ出力を参照できるようにする（`eval()`は副作用なしのため
  余分に呼んでも安全）。
- **実行結果**: 各`expect`系ステップの結果（`Simulator.expect()`の戻り値にステップ番号を
  付加したもの）をすべて蓄積し、失敗があっても実行を中断せず最後まで進める
  （失敗箇所の特定と波形全体の確認を両立するため）。全体の合否は全チェックのAND。

### フェーズ6で確定した実装ルール
- `src/rtlsim/runner.py`の`run_scenario(rtl_source, scenario, top=None)` /
  `run_scenario_file(rtl_path, scenario_path, top=None)`を提供する。
- 処理順序: シナリオの`top`があれば優先し、なければ引数`top`、それも無ければ
  `Simulator.load`の自動決定規則に委ねる。
- 各ステップは`Simulator`の対応するメソッドへそのまま委譲する（`SetStep`→`set`、
  `TickStep`→`tick`、`ExpectStep`/`ExpectAllStep`→直前に`eval()`してから`expect`、
  `TableStep`→行ごとに`set`→`tick(1)`を展開）。
- 戻り値`RunResult`は`passed`（全チェックのAND、チェックが1つも無ければ`True`）、
  `checks`（各`expect`系ステップの結果にステップ番号`step`を付加したもののリスト）、
  `waveform`（`Simulator.waveform()`）を持つ。チェック失敗があっても実行は中断しない。

### フェーズ7で確定した実装ルール
- CLIエントリポイント: `python -m rtlsim run <RTLファイル> <シナリオJSON> [--top NAME] [--out 波形JSON出力先] [--indent N]`
- 標準出力に各`expect`系ステップの結果を1行ずつ`[OK]`/`[NG]`形式で表示し、最後に`PASSED`/`FAILED`を出力する。
- 終了コード: 全チェック成功時0、1つでも失敗があれば1（CI/AIエージェントが成否を機械的に判定できるように）。
- `--out`指定時のみ波形をJSONファイルへ書き出す（未指定時は標準出力の結果表示のみ）。

### フェーズ8で確定した実装ルール
- `src/rtlsim/waveform_export.py`の`to_vcd(widths, waveform)` / `to_ascii_waveform(widths, waveform, signals=None)`を
  提供し、`Simulator.export_vcd()` / `Simulator.ascii_waveform()`から利用できる。
- VCD: 波形ログの変化差分をそのまま`#<cycle>`タイムマーカと値変化に変換する（cycle0のベースラインは
  `$dumpvars`で初期値として出力）。GTKWave等既存の波形ビューアでそのまま開ける。
- ASCII波形: 信号を行、記録されたサイクルを列とするテキスト表。外部ツール不要でターミナル上に
  確認したい場合に使う。
- CLIに`--vcd <出力先>` / `--ascii <出力先>`を追加し、`run`サブコマンド一発で波形確認手段を得られるようにした。

### サンプルRTLテストセット（2026-09-14）
使用感確認のため、`examples/`に複数種類のサンプルRTLを拡充し、対応するシナリオと
`scenarios/manifest.json`（RTL+シナリオの対応表）でテストセットとして管理する。

- `shift_register.sv`: always_ff+if/else+連結+part-select(`data[6:0]`)の組合せ
- `alu.sv`: always_ff+case(複数ラベル)+算術/ビット演算の組合せ
- `bit_reverse.sv`: 純粋な組合せ回路で連結+bit-selectを大量に使用
- `top_dual_counter.sv`: 1ファイル内の複数モジュール定義+同一モジュールの2インスタンス化+レジスタを
  含む階層設計
- `mux2.sv`/`top_and3.sv`/`top_scaler.sv`（既存）にもシナリオを新規作成し全例をカバー

`run_manifest(manifest_path, base_dir=None)`（`src/rtlsim/runner.py`）でmanifestの全エントリを
一括実行できる。CLIでは`python -m rtlsim suite scenarios/manifest.json`で同等のことができる。
`tests/test_examples_suite.py`がこのmanifestを読み込み全例の合否と、`examples/`下の全`.sv`が
 manifestに登録済みか（登録漏れ防止）を回帰テストとして検証する。

### この検証で発見した文法上の不具合と修正
- `postfix "[" INT ":" INT "]" -> part_select` と `postfix "[" expr "]" -> bit_select` が
  同じ`[`直後の数値トークン位置で衢突し（`INT`と`NUMBER`の十進リテラル部分が同一正規表現だったため）、
  `data[6:0]`のような式中のpart-selectがパースエラーになっていた（既存テストはbit-selectのみ使用しており
  未検知だった）。
- 修正: part_selectのmsb/lsbも`expr`としてパースし、`[`直後のトークン型による分岐をなくした
  （`postfix "[" expr [":" expr] "]"`相当へ変更）。Transformer側で`msb`/`lsb`が`Number`ノードでなければ
  エラーとしているため、**part-selectのビット範囲は定数リテラルのみ**（変数を使った可変パートセレクトは非対応）という
  制限が新たに確定した。

### PicoRV32対応の見直し方針（2026-09-15）
PicoRV32フルコアは現行のサブセットから大きく離れているため、フル`picorv32`を一気に動かすのではなく、
PicoRV32内の実モジュールを小さな到達点として順に通す。最初の到達点は`picorv32_regs`（レジスタファイル）。

- 実行可能になった構文/機能: Verilogプリプロセッサ行の無視、パラメータ付きモジュールヘッダの一部、
  ANSIポート内の`reg`/`wire`/複数名継承、`always @(posedge clk)`、メモリ配列宣言、動的メモリ読み出し、
  メモリ配列への非ブロッキング書き込み、`wire name = expr;`形式の宣言時assign。
- 2値モデルでのメモリ範囲外アクセス: 範囲外読み出しは0、範囲外書き込みは無視する。
  PicoRV32の`picorv32_regs`では`~raddr[4:0]`によりx0相当アクセスが`regs[31]`になりうるが、
  実配列は`regs[0:30]`なので、この扱いが必要になる。
- 成果物: [`picorv32_regs_only.v`](../rtl_lite_sim/external_cases/picorv32/picorv32_regs_only.v) と
  [`picorv32_regs_basic.json`](../rtl_lite_sim/external_cases/picorv32/picorv32_regs_basic.json) を追加し、`rtlsim run`でPASSED、VCD/ASCII波形出力も確認済み。
- 追加で対応した構文/機能: `localparam`/`parameter`式の順序付き定数畳み込み、配列範囲式
  （例: `reg [31:0] cpuregs [0:regfile_size-1];`）、`integer`宣言、`initial`/`task`ブロックの構文上の無視、
  `for`/blocking代入の構文受理（実行意味は未実装）。
- 追加で対応した構文/機能: パラメータ値に基づく`generate if`/`else if`/`else`/`endgenerate`の枝選択。
  未選択枝は通常itemへ展開しない。2値モデルとして`x/z`を含む数値リテラルは0へ縮退して解釈する。
- 追加で対応した構文/機能: `always @*`/`always_comb`を組み合わせ手続きとして実行し、
  blocking代入`=`は同一手続きブロック内で即時反映する。属性`(* ... *)`は構文上無視する。
  `for (init; cond; update)`は手続きインタプリタで実行し、無限ループ防止として100000反復で停止する。
  左辺lvalueはスカラ/メモリ要素へのbit-select/part-select代入をサポートする。
- 追加で対応した構文/機能: reduction演算子`|expr`/`&expr`/`^expr`を結果1bitの単項演算として扱う。
- 追加で対応した構文/機能: 連結左辺代入（concat lvalue）と`$signed(expr)`の符号拡張キャスト。
- 追加で対応した構文/機能: `` `ifdef``/`` `ifndef``/`` `else``/`` `endif``の簡易条件評価、
  `FORMAL_KEEP`のような空マクロ付き宣言の保持、`` `assert(...)``相当のマクロ呼び出しのno-op化、
  サイズなしbased literal（例: `'bx`）、`$unsigned(expr)`、算術右シフト`>>>`、indexed part-select（`base +: width`/`base -: width`）。
- 追加で対応した構文/機能（PicoSoC取り込み、2026-12-09）:
  - プリプロセッサ: `` `define``（オブジェクト形式マクロの展開、`\`行継続）・`` `undef``・`` `elsif``。
    行番号は保持する。関数形式マクロ（`` `debug(...)``等）は従来どおり行ごとno-op化する。
    対応の取れない`` `else``/`` `elsif``/`` `endif``はエラーにする。
  - インスタンス接続: 入力ポートへの任意式、出力ポートへのbit/part-select・連結、空接続`.port()`。
    出力ポートへの定数接続はエラーにする。
  - 左辺がbit/part-select・連結の`assign`: 同一信号への部分assignを1本の連結式へ合成する。
    重複ビット、および全体assignとの併用は`MultipleDriversError`にする。
    依存解析は信号単位のため、`assign x[1] = x[0];`のような自己参照は組み合わせループとして扱われる。
  - `casez`/`casex`: リテラルのcase itemに含まれる`z`/`?`（casexでは`x`も）をワイルドカードとして比較する。
    数値リテラルの`?`は`z`と同じ扱い。
  - インスタンスごとのパラメータ特殊化: `#(...)`の上書き値で子モジュールを再構築し、
    `generate if`の枝選択やポート幅に反映する。
  - 子モジュール内のメモリ配列も階層名（例: `memory.mem`）へリネームしてフラット化する。
  - 成果: `picosoc.v`/`spimemio.v`/`simpleuart.v`/`picorv32.v`を無修正のまま`Simulator.load(..., top="picosoc")`で読み込み、
    リセット解除後のフェッチ開始（`0x0010_0000`）まで確認した（`tests/test_verilog_grammar_ext.py`）。
- フル`picorv32.v`はreset smokeシナリオでPASSEDし、VCD/ASCII波形取得まで成功。
  現段階は「構文到達＋最小挙動確認」であり、命令実行・メモリ応答を含む本格的なCPU挙動検証は次段階。

### PicoRV32フルコア対応に必要な残アイテム（優先順）
1. PicoRV32公式`testbench_ez.v`相当のメモリ応答シナリオで、命令フェッチ/ロード/ストア波形を確認（完了）。
  [`picorv32_ez_memory.json`](../rtl_lite_sim/external_cases/picorv32/picorv32_ez_memory.json) で80サイクル実行し、30メモリトランザクション/5ストアを確認。
2. Icarus/Verilatorが利用可能になった時点でゴールデン比較を行う
3. 符号付き演算、幅推論などSystemVerilog式意味論のさらなる拡張
4. 大規模RTL向けの診断改善（未対応構文位置、対応候補、縮退実行時の警告出力）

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
- RTL種別をCPU/データパス/制御系などへ分類し、推奨シナリオを選ぶ`classify`機能の開発方針は
  `docs/classify_roadmap.md` に分離して管理する。
