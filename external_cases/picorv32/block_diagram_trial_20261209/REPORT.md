# PicoRV32 RTL から「第一階層ブロック図」を作図できるか — 検討・試行記録（2026-12-09）

> 問い: 簡易 Verilog シミュレータ `rtl_lite_sim/` を使い、`third_party/picorv32/` 下の RTL を入力として
> 第一階層ブロック図を作図できるか。rtl_lite_sim を使わずにできるなら、それでもよい。
>
> 対象: **PicoSoC（主）**／PicoRV32 コア（副）　形式: Markdown＋SVG

---

## 0. 結論

| 手段 | PicoSoC 第一階層 | PicoRV32 コア | 備考 |
|---|---|---|---|
| ① rtl_lite_sim を**そのまま**使う | **不可**（構文解析で停止） | 解析は通るが、既定パラメータでは子インスタンス 0 個 | 作図機能・構造出力 API も無い |
| ② rtl_lite_sim の文法＋**前処理シム**（本体は無改変） | **可** | **可** | 抽出結果は ③ と**完全一致**（3 スコープとも） |
| ③ rtl_lite_sim を使わない（**pyslang**） | **可** | **可** | IEEE 1800 準拠のエラボレーションで、シム不要 |

- **作図は可能**。成果物は次の 3 枚（いずれも RTL から自動生成。接続はすべて `ファイル:行` の根拠つき）。
  - [figures/picosoc_level1.svg](figures/picosoc_level1.svg)：PicoSoC 第一階層（主成果）
  - [figures/picorv32_core_picosoc_cfg.svg](figures/picorv32_core_picosoc_cfg.svg)：PicoRV32 コア内部（picosoc での cpu 構成）
  - [figures/picorv32_core_default.svg](figures/picorv32_core_default.svg)：PicoRV32 コア内部（既定パラメータ）
- 「rtl_lite_sim を使って」作図した図は ② による（図の元データは経路 A）。経路 B（pyslang）は独立した検算に使い、ブロック・エッジが同一であることを確認した。
- rtl_lite_sim も pyslang も**描画機能は持たない**。環境に yosys / netlistsvg / Graphviz も無いため、
  レイアウトと SVG 出力は純 Python で自作した（[blockdiag.py](blockdiag.py)）。
- ① で止まる原因は rtl_lite_sim の文法の範囲外の記述（接続式、assign 左辺のビット選択、`casez`、マクロ値のモジュール名）と、
  generate の評価に親の上書きパラメータが反映されないこと。改善案は §7 に記す。

![PicoSoC 第一階層ブロック図](figures/picosoc_level1.svg)

---

## 1. 目的と「第一階層」の定義

| 対象 | 第一階層として描くもの |
|---|---|
| PicoSoC（`module picosoc`） | 直下の 4 インスタンス（cpu / spimemio / simpleuart / memory）＋ picosoc.v 内のグルー論理（assign / always）＋外部ポート群 |
| PicoRV32 コア（`module picorv32`） | コアは 1 モジュールにフラットに書かれ、既定では子インスタンスが無い。そこでソース中の節見出しコメント（`// Memory Interface` 等）で区切った文の集まりを機能ブロックとし、インスタンスと外部ポート群を加える |

ブロック間の線は「信号を**書く**ブロック → その信号を**読む**ブロック」。同じ組の信号は 1 本に束ね、ビット幅の合計を付ける。

---

## 2. 実行方針

1. **まず rtl_lite_sim をそのまま当てる（T1）**。止まる場合は止まった箇所と原因を記録する。
2. **rtl_lite_sim 本体は改変しない**。不足分は入力テキストの前処理（シム）で補う（経路 A）。行番号は保存し、根拠の行がずれないようにする。
3. **rtl_lite_sim を使わない独立経路**を pyslang で用意し（経路 B）、抽出結果を突き合わせる（T4）。
4. 作図は経路 A の抽出結果から行う。ブロック化と配置は自動で行い、手作業の注記（日本語ブロック名など）は設定として分離し、明示する。
5. 全工程を 1 本のスクリプト [run_trial.py](run_trial.py) にまとめ、各工程の時刻・可否・所要時間を [results/trial_log.json](results/trial_log.json) に残す。

| 工程 | 内容 | 合否基準 |
|---|---|---|
| T0 | 環境確認（外部 EDA／作図ツールの有無） | 記録のみ |
| T1 | `rtlsim.parser.parse_source` をそのまま適用 | 解析可否と停止箇所 |
| T2 | 経路 A: rtl_lite_sim の文法＋シム S1〜S4 で 3 スコープを抽出 | 3 スコープの抽出完了 |
| T3 | 経路 B: pyslang でエラボレーションして同じ形式で抽出 | 停止するエラー 0 |
| T4 | A と B を突き合わせ | 文・インスタンス・ポートが完全一致 |
| T5 | PicoSoC 第一階層の作図 | SVG 出力、エッジが B 由来と一致 |
| T6 | PicoRV32 コア内部の作図（2 構成） | 同上 |

---

## 3. 環境

| 項目 | 値 |
|---|---|
| OS | Windows |
| Python | 3.14.6（`rtl_lite_sim\.venv`） |
| rtl_lite_sim | ワークスペース版（文法 `src/rtlsim/grammar.lark`、Lark 1.3.1 LALR）。本体は無改変 |
| pyslang | 12.2.0（経路 B 専用の一時 venv `%TEMP%\bd_trial_pyslang_venv` に導入し、試行後に削除） |
| yosys / iverilog / verilator / dot / netlistsvg | いずれも PATH に無し（T0 で確認） |
| 入力 RTL | `third_party/picorv32` commit `ef203c2b0a3fb793280f5114941416c425c5b461`（未変更）。picorv32.v、picosoc/picosoc.v、spimemio.v、simpleuart.v |

---

## 4. 時系列の試行記録

### 4.1 タイムライン

時刻はファイルのタイムスタンプと実行ログによる（「頃」はおおよその時刻）。

| 時刻 | 作業 | 結果・判断 |
|---|---|---|
| 17:21 頃 | 環境調査 | 外部 EDA／作図ツール無し。rtl_lite_sim の venv（Python 3.14.6、lark 1.3.1）を確認。手描きの参考図 `picosoc/overview.svg` を発見 |
| 17:2x〜17:4x 頃 | T1 を手動で試行 | picorv32.v・simpleuart.v は OK、spimemio.v・picosoc.v は NG（§4.3） |
| 17:42 | 一時 venv に pyslang 12.2.0 を導入し、API を調査 | 経路 B が成立する見込みを得た |
| 17:51 | 試行フォルダーを作成 | — |
| 17:52〜17:57 | 経路 A 抽出器 [frontend_rtlsim.py](frontend_rtlsim.py) を作成 | シム S1〜S4 を実装 |
| 17:56〜17:57 | 経路 B 抽出器 [frontend_pyslang.py](frontend_pyslang.py) を作成 | — |
| 17:58 頃 | A と B を手動で突き合わせ | 違いは A のシムが作る内部ワイヤ `__bd_conn__*` が幅一覧に出る点だけ。除外して完全一致 |
| 18:02 | 作図器 [blockdiag.py](blockdiag.py) を作成 | — |
| 18:05:36〜40 | [run_trial.py](run_trial.py) で初回の全工程実行 | T0〜T6 すべて想定どおり完了 |
| 18:07 | 目視確認 1 | PicoSoC 図で、iomem_wdata を書くだけの assign（picosoc.v:115）が単独のグルーブロックになり、ブロックが 1 つ余分だった。**修正**: 同じ外部出力ポート群（iomem_*）を書く文を同じクラスタにまとめ、グルー論理を左寄りに並べた。→ 18:07:46 に再実行 |
| 18:09 | 目視確認 2 | コア図の縦幅が 2651px と過大で、メモリ出力ポートへの線が階段状になる。緩和反復を 60→300 回に増やしたが改善せず（2900px） |
| 18:12 | 原因を特定して修正 | 重なりの解消が「下へ押す」だけだったため、反復のたびに全体が下へずれ、疎な長い線が取り残されていた。**修正**: 間隔制約つき最小二乗（PAVA による等調回帰）に置き換え → 1604px、階段状の線も解消 |
| 18:15 | 目視確認 3 | PicoSoC 図でモジュール境界のラベルがヘッダの注記と重なっていた。**修正**: 境界を先に計算し、図の開始位置を決めるようにした |
| 18:17:00〜03 | 名前の圧縮表記を修正（`mem_*(5)` → `mem_la_*(5)`）し、**最終実行** | 全工程 OK。3 図を headless Edge で PNG にして目視し、問題無し |
| 18:20 頃 | 資料の記載を RTL・抽出結果と照合 | エッジ 7 の根拠行、未接続ポート数（17 本）、`ifndef` の説明などを修正 |
| 18:25:06〜09 | 再現性の確認として、同じコマンドで全工程を再実行 | 全工程 OK（§4.2）。3 図の SVG は 18:17 版とバイト単位で同一（SHA-256 一致） |

### 4.2 最終実行ログ（[results/trial_log.json](results/trial_log.json)、18:25 の再実行分）

| 工程 | 時刻 | 内容 | 結果 | 秒 | 主な記録 |
|---|---|---|---|---|---|
| T0 | 18:25:06 | 環境確認 | OK | 0.007 | yosys/iverilog/verilator/dot/netlistsvg すべて無し |
| T1 | 18:25:06 | parse_source: picorv32.v 単体 | OK | 0.218 | 8 モジュール |
| T1 | 18:25:06 | parse_source: simpleuart.v 単体 | OK | 0.009 | — |
| T1 | 18:25:06 | parse_source: spimemio.v 単体 | **NG** | 0.006 | spimemio.v:86 |
| T1 | 18:25:06 | parse_source: picosoc.v 単体 | **NG** | 0.007 | picosoc.v:162 |
| T1 | 18:25:06 | parse_source: picosoc 一式（4 ファイル連結） | **NG** | 0.011 | picosoc.v:162 |
| T2 | 18:25:07 | 経路 A: picosoc 一式（シム付き） | OK | 0.923 | 本体をスタブ化: spimemio, spimemio_xfer |
| T2 | 18:25:08 | 経路 A: picosoc.cpu（S4 でパラメータを特殊化） | OK | 1.131 | インスタンス: pcpi_mul, pcpi_div, cpuregs |
| T2 | 18:25:09 | 経路 A: picorv32 単体（既定パラメータ） | OK | 0.42 | インスタンス無し |
| T3 | 18:25:09 | 経路 B: pyslang | OK | 0.394 | 停止するエラー 0 |
| T4 | 18:25:09 | A と B の突き合わせ | OK | 0.001 | 3 スコープとも一致 |
| T5 | 18:25:09 | 作図 picosoc_level1 | OK | 0.027 | 13 ブロック、19 エッジ、交差 6 |
| T6 | 18:25:09 | 作図 picorv32_core_picosoc_cfg | OK | 0.06 | 19 ブロック、34 エッジ、交差 16 |
| T6 | 18:25:09 | 作図 picorv32_core_default | OK | 0.048 | 16 ブロック、24 エッジ、交差 3 |

### 4.3 T1: rtl_lite_sim をそのまま適用した結果（[results/t1_rtlsim_asis.json](results/t1_rtlsim_asis.json)）

| 入力 | 結果 | エラー（原文） | 該当行 | 原因（rtl_lite_sim 側） |
|---|---|---|---|---|
| picorv32.v 単体 | OK | — | — | ただし既定パラメータでは `picorv32` の子インスタンスが 0 個 |
| simpleuart.v 単体 | OK | — | — | — |
| spimemio.v 単体 | NG | `UnexpectedToken: Unexpected token Token('LSQB', '[') at line 86, column 18.` | spimemio.v:86 `assign cfgreg_do[31] = config_en;` | `assign_stmt: "assign" NAME "=" expr ";"`（grammar.lark:41）。左辺に名前しか書けない |
| picosoc.v 単体 | NG | `UnexpectedToken: Unexpected token Token('OP_AND', '&&') at line 162, column 22.` | picosoc.v:162 `.valid  (mem_valid && mem_addr >= 4*MEM_WORDS && mem_addr < 32'h 0200_0000),` | `conn_value` は NAME か INT だけ（grammar.lark:58–59）。接続に式を書けない |
| picosoc 一式 | NG | 同上 | 同上 | 同上 |

T1 の時点では見えないが、経路 A を進めて判明した追加の制約:

- spimemio.v:464 `casez (...)`：文法は `case` だけを持ち、`casez` が無い（grammar.lark:92）。
- picosoc.v:211 `` `PICOSOC_MEM memory (...) ``、picorv32.v:1376 `` `PICORV32_REGS cpuregs (...) ``：プリプロセッサは `` `ifdef `` 系以外のバッククォート行を空行などに置き換えるため、マクロで書いたモジュール名が消える。picorv32.v 単体では `PICORV32_REGS` が未定義なので、1376 行は `` `ifndef PICORV32_REGS ``（1336 行）の `` `else `` 側として除外され、問題にならない。picosoc.v（`` `define PICORV32_REGS picosoc_regs ``）と連結すると、この行が有効になって問題が表に出る。
- generate の if/else は、そのモジュール自身の既定パラメータで評価される。picosoc が cpu に渡す `ENABLE_MUL=1` / `ENABLE_DIV=1` 等が反映されず、pcpi_mul / pcpi_div が現れない。

### 4.4 T2: 経路 A（rtl_lite_sim の文法＋前処理シム）

rtl_lite_sim の `preprocess_source` → Lark 文法 → `HdlTransformer` をそのまま使う。入力テキストだけを次のシムで書き換える。シムはすべて**行数を変えない**。

| シム | 内容 | 適用箇所（[results/routeA_scopes.json](results/routeA_scopes.json) の記録） |
|---|---|---|
| S1 マクロ展開 | 識別子 1 個を値とする `` `define `` を展開 | picosoc.v:211 `PICOSOC_MEM`→`picosoc_mem`、picorv32.v:1376 `PICORV32_REGS`→`picosoc_regs`（2 件） |
| S2 接続式の持ち上げ | `.port(式)` を同じ行の `wire __bd_conn__<inst>__<port> = (式);` に移し、接続を名前にする | 9 件: spimemio.valid（picosoc.v:162）、.addr（:164）、.cfgreg_we（:185）、simpleuart.reg_div_we（:197）、.reg_dat_we（:201）、.reg_dat_re（:202）、memory.wen（:215）、.addr（:216）、cpuregs.wen（picorv32.v:1378） |
| S3 適応的スタブ化 | 解析できないモジュールは、ヘッダ（ANSI 形式のポート宣言）を残して本体を空行にする | spimemio（spimemio.v:86 で失敗）、spimemio_xfer（spimemio.v:464 で失敗） |
| S4 パラメータ特殊化 | 親の `#(...)` の値を子モジュールのヘッダの既定値に書き込み、generate をその値で評価させる | picosoc.cpu 用: STACKADDR=1024, PROGADDR_RESET=0x100000, PROGADDR_IRQ=0, BARREL_SHIFTER=1, COMPRESSED_ISA=1, ENABLE_COUNTERS=1, ENABLE_MUL=1, ENABLE_DIV=1, ENABLE_FAST_MUL=0, ENABLE_IRQ=1, ENABLE_IRQ_QREGS=0（11 件すべて適用） |

S3 は子モジュールの**内部**を捨てるだけで、ポートの向きと幅は残る。picosoc の第一階層（spimemio の外側の接続）には影響しない。このことは T4 の一致で裏付けている。
spimemio の**内部**（第二階層）を描く場合は経路 B を使う必要がある。

抽出結果（スコープごと）: ポート（向き・幅）、パラメータ、信号幅、文（assign / 宣言時代入 / always_ff / always_comb / 接続式）ごとの読み書き集合、インスタンスのポートごとの接続（読み書き集合、区分 wiring / logic / const / unconnected）、各要素の `ファイル:行`。

| スコープ | 文 | インスタンス |
|---|---|---|
| picosoc | 19 | 4（cpu, spimemio, simpleuart, memory） |
| picosoc.cpu（S4 適用） | 46 | 3（pcpi_mul, pcpi_div, cpuregs = picosoc_regs） |
| picorv32（既定） | 51 | 0 |

### 4.5 T3: 経路 B（pyslang、rtl_lite_sim を使わない）

4 ファイルを 1 つの構文木として読み込み（ファイルをまたぐマクロのため）、top=picosoc と top=picorv32 で別々にエラボレーションした。

| top | 診断数 | うち error | 停止するエラー | 主な内訳 |
|---|---|---|---|---|
| picosoc | 169 | 3 | 0 | error 3 件はすべて `MissingTimeScale`（エラボレーション結果には影響しない）。警告は WidthExpand 27、CaseDefault 29 など |
| picorv32 | 92 | 0 | 0 | — |

得られた階層は picosoc → cpu（picorv32: pcpi_mul, pcpi_div, cpuregs=picosoc_regs）, spimemio（xfer=spimemio_xfer）, simpleuart, memory（picosoc_mem）。
pyslang の警告 `UnconnectedOutputPort` 13 件と `UnconnectedInputPort` 4 件の合計 17 件は、経路 A から求めた「cpu の未接続ポート」17 本（`trap`, `mem_la_*` 5 本, `pcpi_*` 8 本, `eoi`, `trace_valid`, `trace_data`）と数が一致する。

### 4.6 T4: 経路 A と経路 B の突き合わせ（[results/crosscheck.json](results/crosscheck.json)）

比較項目: 文 ID（`ファイル:行`）、文の種別、読み書き集合、インスタンス名・モジュール名・行・パラメータ、インスタンスポートの向き・幅・区分・読み書き集合、モジュールポート。

| スコープ | 文（A / B） | インスタンス（A / B） | 判定 |
|---|---|---|---|
| picosoc | 19 / 19 | 4 / 4 | **完全一致** |
| picosoc.cpu | 46 / 46 | 3 / 3 | **完全一致** |
| picorv32 | 51 / 51 | 0 / 0 | **完全一致** |

さらに 3 図とも、経路 B の抽出結果から同じ手順でグラフを作ると、**ブロック名とエッジ（始点・終点・信号）が同一**になる（`edges_identical_to_routeB: true`）。

### 4.7 T5: PicoSoC 第一階層ブロック図

![PicoSoC 第一階層](figures/picosoc_level1.svg)

ブロックの作り方:

- **インスタンス**: 直下の 4 個をそのまま使う。
- **グルー論理**: picosoc.v 内の文を union-find で自動的にまとめる。まとめる条件は、互いの書込み→読込み、共通の読込み信号（clk / resetn は除く）、同じ外部出力ポート群への書込みのいずれか。結果は「IRQ ベクタ組立」（picosoc.v:86–89）と「システムバス制御」（picosoc.v:112–215）の 2 個。
- **外部ポート**: 名前の接頭辞でまとめる（iomem_*、irq_*、flash_*、ser_*）。clk / resetn は全ブロックに配られるため省いた。

ブロック一覧（[results/tables.md](results/tables.md) から転記）:

| ブロック | 種別 | 根拠 | 文/ポート数 |
|---|---|---|---|
| PicoRV32 CPU | インスタンス | picosoc.v:134 | 27 |
| XIP SPI Flash コントローラ | インスタンス | picosoc.v:159 | 23 |
| UART | インスタンス | picosoc.v:190 | 12 |
| オンチップ SRAM | インスタンス | picosoc.v:211（WORDS=256 → 1024 B） | 5 |
| IRQ ベクタ組立 | グルー論理 | picosoc.v:86–89 | 3 |
| システムバス制御 | グルー論理 | picosoc.v:112–215 | 16 |
| iomem ユーザ回路I/F（入力／出力） | 外部ポート群 | iomem_rdata, iomem_ready ／ iomem_addr, iomem_valid, iomem_wdata, iomem_wstrb | 2 / 4 |
| 外部割込み（入力） | 外部ポート群 | irq_[5-7] | 3 |
| SPI Flash 端子（入力／出力） | 外部ポート群 | flash_io[0-3]_di ／ flash_clk, flash_csb, flash_io[0-3]_do, flash_io[0-3]_oe | 4 / 10 |
| シリアル端子（入力／出力） | 外部ポート群 | ser_rx ／ ser_tx | 1 / 1 |

エッジ一覧（番号は図中のバッジと一致）:

| # | 接続（書く側 → 読む側） | bit | 信号 | 書く側の根拠 | 読む側の根拠 |
|---|---|---|---|---|---|
| 1 | iomem ユーザ回路I/F（入力） → システムバス制御 | 33 | iomem_rdata, iomem_ready | port | picosoc.v:127, :130 |
| 2 | 外部割込み（入力） → IRQ ベクタ組立 | 3 | irq_[5-7] | port | picosoc.v:89 |
| 3 | SPI Flash 端子（入力） → XIP SPI Flash コントローラ | 4 | flash_io[0-3]_di | port | spimemio.flash_io*_di（picosoc.v:159） |
| 4 | シリアル端子（入力） → UART | 1 | ser_rx | port | simpleuart.ser_rx（picosoc.v:190） |
| 5 | IRQ ベクタ組立 → PicoRV32 CPU | 32 | irq | picosoc.v:89 | cpu.irq（picosoc.v:134） |
| 6 | PicoRV32 CPU → オンチップ SRAM | 64 | mem_addr, mem_wdata | cpu.mem_addr / mem_wdata（picosoc.v:134） | memory.addr / wdata（picosoc.v:211） |
| 7 | PicoRV32 CPU → システムバス制御 | 69 | mem_addr, mem_valid, mem_wdata, mem_wstrb | cpu.*（picosoc.v:134） | 接続式 6 件（memory.wen ほか）、picosoc.v:112–115, :117, :120, :123, :208 |
| 8 | PicoRV32 CPU → XIP SPI Flash コントローラ | 64 | mem_addr, mem_wdata | cpu.*（picosoc.v:134） | spimemio.addr / cfgreg_di（picosoc.v:159） |
| 9 | PicoRV32 CPU → UART | 32 | mem_wdata | cpu.mem_wdata（picosoc.v:134） | simpleuart.reg_dat_di / reg_div_di（picosoc.v:190） |
| 10 | システムバス制御 → オンチップ SRAM | 4 | wen（接続式） | 接続式 memory.wen | memory.wen（picosoc.v:211） |
| 11 | システムバス制御 → iomem ユーザ回路I/F（出力） | 69 | iomem_addr, iomem_valid, iomem_wdata, iomem_wstrb | picosoc.v:112–115 | port |
| 12 | システムバス制御 →（戻り）PicoRV32 CPU | 33 | mem_rdata, mem_ready | picosoc.v:127, :130 | cpu.mem_rdata / mem_ready（picosoc.v:134） |
| 13 | システムバス制御 → XIP SPI Flash コントローラ | 5 | cfgreg_we（接続式）, valid（接続式） | 接続式 | spimemio.cfgreg_we / valid（picosoc.v:159） |
| 14 | システムバス制御 → UART | 6 | reg_dat_re, reg_dat_we, reg_div_we（いずれも接続式） | 接続式 | simpleuart.*（picosoc.v:190） |
| 15 | オンチップ SRAM →（戻り）システムバス制御 | 32 | ram_rdata | memory.rdata（picosoc.v:211） | picosoc.v:130 |
| 16 | XIP SPI Flash コントローラ →（戻り）システムバス制御 | 65 | spimem_rdata, spimem_ready, spimemio_cfgreg_do | spimemio.*（picosoc.v:159） | picosoc.v:127, :130 |
| 17 | XIP SPI Flash コントローラ → SPI Flash 端子（出力） | 10 | flash_clk, flash_csb, flash_io[0-3]_do, flash_io[0-3]_oe | spimemio.*（picosoc.v:159） | port |
| 18 | UART →（戻り）システムバス制御 | 65 | simpleuart_reg_dat_do, simpleuart_reg_dat_wait, simpleuart_reg_div_do | simpleuart.*（picosoc.v:190） | picosoc.v:127, :130 |
| 19 | UART → シリアル端子（出力） | 1 | ser_tx | simpleuart.ser_tx（picosoc.v:190） | port |

抽出時の注記（自動検出）:

- 書かれるが読まれない信号: `mem_instr`（picosoc.v:99 で宣言し、:150 で cpu の出力を受けるだけ）
- 未接続のインスタンスポート: cpu の 17 本（`trap`, `mem_la_*` 5 本, `pcpi_*` 8 本, `eoi`, `trace_valid`, `trace_data`）
- 除外した文・孤立したブロック: なし

#### 手描きの公式概要図（`third_party/picorv32/picosoc/overview.svg`）との対応

| overview.svg | 自動生成図 | 一致度 |
|---|---|---|
| PicoRV32 | PicoRV32 CPU（cpu） | 一致。図にはパラメータ（COMPRESSED_ISA=1, ENABLE_MUL=1, ENABLE_DIV=1, ENABLE_IRQ=1）も出る |
| XIP SPI Flash Controller | XIP SPI Flash コントローラ（spimemio） | 一致 |
| UART | UART（simpleuart） | 一致 |
| SRAM (default 1kB) | オンチップ SRAM（memory, WORDS=256 → 1024 B） | 一致（容量も RTL から算出） |
| 32 Bit System Bus | 「システムバス制御」ブロック（アドレスデコード・ready/rdata 選択）＋ cpu から各スレーブへの mem_addr / mem_wdata の直結 | 一致。バスが「アドレスデコードと戻り値の選択」という論理として見える |
| Your Circuit（GPIO Controller, Custom Block） | iomem ユーザ回路I/F（入力／出力） | 一致。picosoc の外にある回路なので、ポート群として表れる |
| FLASH_SCK / CSB / IO0–3 | SPI Flash 端子（flash_clk, flash_csb, flash_io[0-3]_do/_oe/_di） | 一致。双方向端子は RTL 上で do / oe / di に分かれている |
| SERIAL_TX / RX | シリアル端子（ser_tx / ser_rx） | 一致 |
| SYSTEM_CLOCK / RESET | clk / resetn | 図から意図的に省略 |
| （無し） | 外部割込み irq_[5-7] → IRQ ベクタ組立 | RTL にだけある要素 |
| Your Chip（外枠） | — | picosoc の外なので対象外 |

### 4.8 T6: PicoRV32 コア内部ブロック図

コアは `module picorv32` 1 個にフラットに書かれている。ブロックは次の順で決める。

1. 接頭辞規則（その文が書く信号の過半数で判定）: `alu_*` → ALU、`cpuregs*` → Register File I/F
2. ソース中の節見出しコメントによる区切り（picorv32.v: 255 `Internal PCPI Cores`、349 `Memory Interface`、644 `Instruction Decoder`、1170 `Main State Machine`）。最初の見出しより前の文は「冒頭部」とする。
3. インスタンスはそのまま 1 ブロックにする。

2102 行の `// Formal Verification` の直後は `` `ifdef FORMAL `` で、既定では解析対象外。

**(a) picosoc での cpu 構成（S4 で特殊化）**：MUL/DIV が有効になり、乗算器・除算器（PCPI）とレジスタファイル（picosoc_regs）がインスタンスとして現れる。

![PicoRV32 コア（picosoc 構成）](figures/picorv32_core_picosoc_cfg.svg)

**(b) 既定パラメータ・単体**：PCPI 内蔵コアは無効（Internal PCPI Cores は picorv32.v:299–325 の定数 assign と選択の always だけ）。レジスタファイルは内部配列 `cpuregs` で、インスタンスは無い。

![PicoRV32 コア（既定）](figures/picorv32_core_default.svg)

| ブロック | (a) picosoc 構成 | (b) 既定 |
|---|---|---|
| Memory Interface | picorv32.v:362–565（14 文） | 同左 |
| Instruction Decoder | picorv32.v:679–858（6 文） | 同左 |
| Main State Machine | picorv32.v:1213–1402（5 文） | 同左 |
| ALU（`alu_*` 規則） | picorv32.v:1239–1249（2 文） | 同左 |
| Register File I/F（`cpuregs*` 規則） | picorv32.v:1309–1387（6 文、接続式 wen を含む） | picorv32.v:1309–1348（3 文） |
| Internal PCPI Cores | picorv32.v:325（1 文） | picorv32.v:299–325（9 文） |
| 冒頭部（最初の節見出しより前） | picorv32.v:191–192（pcpi_rs1/rs2） | 同左 |
| 乗算器（PCPI） | picorv32.v:286 picorv32_pcpi_mul | — |
| 除算器（PCPI） | picorv32.v:306 picorv32_pcpi_div | — |
| レジスタファイル | picorv32.v:1376 picosoc_regs | — |
| エッジ数 / 交差数 | 34 / 16 | 24 / 3 |

両構成で自動的に除外したもの（[results/tables.md](results/tables.md) に一覧あり）:

- 書込みが無い文: picorv32.v:546（`` `assert `` だけの always）
- 誰にも読まれない値だけを作る文: picorv32.v:183–189（`dbg_mem_*`）、:375（`mem_busy`）、:1186（`dbg_ascii_state`）
- 書かれるが読まれない信号（他の有効な出力と同じ always 内にあるため、文は残している）: dbg_insn_addr, dbg_rs1val, dbg_rs1val_valid, dbg_rs2val, dbg_rs2val_valid, dbg_valid_insn

コア図の全エッジ表（34 本と 24 本）は [results/tables.md](results/tables.md) にある。

---

## 5. 判定

- **rtl_lite_sim を「そのまま」使って作図することは不可**。PicoSoC 一式は picosoc.v:162 の接続式で、spimemio.v は :86 で構文解析が止まる。止まらない場合でも、rtl_lite_sim には構造（インスタンス・接続・読み書き関係）を外へ出す API も作図機能も無い。
- **rtl_lite_sim の文法とトランスフォーマーを流用し、入力の前処理（S1〜S4）と構造抽出・作図のコードを外付けすれば可能**。PicoSoC 第一階層とコア内部の両方を描けた。抽出結果は標準準拠のフロントエンド（pyslang）と完全に一致した。
- **rtl_lite_sim を使わずに pyslang だけでも可能**。シムが不要で、spimemio の内部（第二階層）まで扱える。
- 推奨: 継続して使う場合は **pyslang を抽出の正とし、作図器（blockdiag.py）を共用**するのが最も手堅い。rtl_lite_sim を軸にしたい場合は、§7 の文法拡張を行えばシムを外せる。

## 6. 制約と注意

- **手作業の注記**（[run_trial.py](run_trial.py) の `soc_config` / `core_config`）: 日本語のブロック名、ポート群の名前、グルーブロックの名前（mem_ready を含むブロック → システムバス制御、irq を含むブロック → IRQ ベクタ組立）、節見出しの日本語訳、接頭辞規則（`alu_` / `cpuregs`）、並び順のヒント。**接続（エッジ）と根拠の行は全て自動抽出**で、注記はそれに名前を付けるだけ。
- 経路 A では spimemio / spimemio_xfer の本体をスタブ化しているため、spimemio の内部ブロック図は経路 A では描けない（第一階層には影響しない）。
- `` `ifdef `` は既定（未定義）で評価する（DEBUGREGS、FORMAL などは含まない）。picosoc.v 内の `` `define PICORV32_REGS `` は有効。
- clk / resetn は図から省いている。
- ビット幅は束ねた信号の宣言幅の合計。接続式は接続先ポートの幅で数える。
- 配置は自作の簡易 Sugiyama 法（層割当て → 重心法で並べ替え → 等調回帰で y 座標を決定）。交差は最小化を試みているが、最適とは限らない（6 / 16 / 3）。右から左へ戻る線は破線で描く。
- 目視確認は、SVG を headless Edge で PNG にして行った。この PNG は成果物に含めない。

## 7. rtl_lite_sim への改善提案（今回のシムが不要になる順）

| 優先 | 提案 | 根拠（今回止まった箇所） | 代わりに使ったシム |
|---|---|---|---|
| 1 | インスタンス接続に任意の式を許す（`conn_value: expr`） | picosoc.v:162 ほか 9 箇所 | S2 |
| 2 | assign の左辺にビット選択・部分選択・連結を許す | spimemio.v:86 | S3 |
| 3 | `casez` / `casex` を許す | spimemio.v:464 | S3 |
| 4 | 識別子マクロ（`` `define X name ``）の展開、`` `elsif `` | picosoc.v:211, picorv32.v:1376 | S1 |
| 5 | generate の評価に、親の `#(...)` による上書きを反映する（インスタンスごとのエラボレーション） | picorv32.v の pcpi_mul / pcpi_div（ENABLE_MUL/DIV） | S4 |
| 6 | AST に位置情報（行）を持たせ、構造（インスタンス、ポート接続、文ごとの読み書き集合）を出力する API を設ける | 図の根拠付け全般 | 経路 A の抽出器で Lark の `meta.line` を独自に取得 |

## 8. 再現手順（PowerShell、`rtl_lite_sim` フォルダーで実行）

前提: `rtl_lite_sim` の親フォルダーに `third_party/picorv32` があること。

```powershell
# （任意）経路 B 用に pyslang を一時 venv へ導入
.venv\Scripts\python.exe -m venv $env:TEMP\bd_trial_pyslang_venv
& $env:TEMP\bd_trial_pyslang_venv\Scripts\python.exe -m pip install pyslang==12.2.0

# 全工程 T0〜T6 を実行（results/, figures/, provenance.json を上書き）
$env:PYTHONIOENCODING = "utf-8"
.venv\Scripts\python.exe external_cases\picorv32\block_diagram_trial_20261209\run_trial.py `
  --pyslang-python $env:TEMP\bd_trial_pyslang_venv\Scripts\python.exe

# 後片付け（任意）
Remove-Item -Recurse -Force $env:TEMP\bd_trial_pyslang_venv
```

`--pyslang-python` を省くと T3 / T4 は SKIP になる。図は経路 A だけで生成される。全工程の所要時間は約 3 秒。

## 9. ファイル一覧

| ファイル | 内容 |
|---|---|
| [REPORT.md](REPORT.md) | 本資料 |
| [run_trial.py](run_trial.py) | 全工程の実行（T0〜T6）、作図設定（手作業の注記）、突き合わせ、表の生成、来歴の記録 |
| [frontend_rtlsim.py](frontend_rtlsim.py) | 経路 A: rtl_lite_sim の文法＋シム S1〜S4、構造抽出 |
| [frontend_pyslang.py](frontend_pyslang.py) | 経路 B: pyslang でのエラボレーションと構造抽出（pyslang 入りの Python で単独実行） |
| [blockdiag.py](blockdiag.py) | ブロック化、グラフ構築、レイアウト、SVG 出力（外部依存なし） |
| [figures/](figures/) | 成果の SVG 3 枚 |
| [results/tables.md](results/tables.md) | 3 図のブロック表・エッジ表と根拠（自動生成） |
| [results/trial_log.json](results/trial_log.json) | 工程ごとの時刻、可否、所要時間、詳細 |
| [results/t1_rtlsim_asis.json](results/t1_rtlsim_asis.json) | T1 の結果（エラー原文と該当行） |
| [results/routeA_scopes.json](results/routeA_scopes.json) / [results/routeB_scopes.json](results/routeB_scopes.json) | 経路 A / B の抽出結果（シムの記録を含む） |
| [results/crosscheck.json](results/crosscheck.json) | A と B の突き合わせ結果 |
| results/graph_*.json | 各図のブロック・エッジ・注記・配置統計 |
| [provenance.json](provenance.json) | 入力 RTL の commit と SHA-256、rtl_lite_sim の文法・パーサーの SHA-256、スクリプトの SHA-256、ツールのバージョン |

## 付録: 来歴（[provenance.json](provenance.json) より）

| 項目 | 値 |
|---|---|
| 生成日時 | 2026-12-09T18:25:09 |
| third_party/picorv32 commit | `ef203c2b0a3fb793280f5114941416c425c5b461`（作業ツリーに変更なし） |
| picosoc.v SHA-256 | `6b49cdeed008354633e2ad54d4ba9d880dec8907de9efeeef113696bc44df663` |
| picorv32.v SHA-256 | `fd142889e8178ef67f1cff17cb2d18b3adae56fcae2badf7cbcc4c4f5ac7960e` |
| spimemio.v SHA-256 | `d95de3da003a2d7bed75131651844b29f9ba29ec725efe42141a1933ce00fc1e` |
| simpleuart.v SHA-256 | `52859894bfe1025131b44b987d09bb8bdfd04b6c2e2ef89ccc727cf09ad2caf1` |
| rtl_lite_sim grammar.lark SHA-256 | `9112e1a1b8a13d67c10450b70e40d2968ca3d22a8ee11b3db3e2c26245283ef9` |
| rtl_lite_sim parser.py SHA-256 | `c7708eb1c3f3b4916387374a97dcb60e953b2372e563fe68c372a77678fd4532` |
| ツール | Python 3.14.6、lark 1.3.1、pyslang 12.2.0 |
