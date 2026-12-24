# Motion_Estimation_Hardware_Verilog 仕様書（rtl_lite_sim による動作解析）

- 対象: [yigitbektasgursoy/Motion_Estimation_Hardware_Verilog](https://github.com/yigitbektasgursoy/Motion_Estimation_Hardware_Verilog) のコミット `7e98bef`（2024-06-17）にある `rtl/` の 8 ファイル（MIT ライセンス）。RTL はこのリポジトリに複製していない。
- 方法: RTL を書き換えずに rtl_lite_sim で動かし、波形と数値から動作を読み取った（2026-12-24、R3）。期待値は Python の全探索で作った。
- 経過: 作業の順序、失敗と対処は [WORKLOG.md](WORKLOG.md) にある。

表記の決まり:

- **確認済み**: rtl_lite_sim の実行結果（波形、数値）で確かめた。
- **推定**: RTL を読んだだけで、実行では確かめていない。
- 本文の `0x` は 16 進数である。タイミングチャートのバスの値は 16 進数で、`0x` を付けない。
- 「列 n」はタイミングチャートの列の番号である。数え方は [8.1](#81-チャートの読み方) で説明する。

## 1. 概要

全探索ブロックマッチングによる動き推定の SAD 計算器である。16×16 画素の参照ブロック RB を、31×31 画素の探索窓 SW の中で、縦 dy、横 dx（どちらも 0〜15）の 256 通りにずらす。各位置で次の絶対差分和（SAD）を求め、その最小値を `out_min_SAD` に出す。

SAD(dy, dx) = Σ(r = 0〜15) Σ(c = 0〜15) |RB[r][c] − SW[r + dy][c + dx]|

- 11 ケースのすべてで、`out_min_SAD` が Python の全探索の最小値と一致した。各 PE が出した 256 個の SAD も、全探索の表とすべて一致した（**確認済み**、[10 章](#10-検証結果)）。
- 最小となる位置 (dy, dx)、つまり動きベクトルは出力しない。出力ポートは `out_min_SAD` と `out_DONE` だけである（**確認済み**）。README は `MinTrackerComp` を "to find the optimal motion vector" と説明しているが、`MinTrackerComp` が保持するのは最小値だけである。
- 16 個の処理要素 PE0〜PE15 が縦ずれ dy = 0〜15 を分担し、横ずれ dx を 256 サイクルごとに 1 つ進める。`me_enable` を上げてから `out_DONE` が 1 になるまで 4114 サイクルかかる（**確認済み**、全ケースで同じ）。制約ファイル（`constraint/Constraint.xdc`）のクロック周期 32 ns（31.25 MHz）では 131.6 µs になる。

## 2. 外部インターフェース

### 2.1 ポート

| ポート | 向き | 幅 | 説明 |
|---|---|---|---|
| `in_clk` | 入力 | 1 | クロック。全レジスタとメモリは立ち上がりで動く |
| `in_rst` | 入力 | 1 | 正論理の非同期リセット。`ControlUnit`、PE、`MinTrackerComp` を初期化する。メモリの中身は初期化しない |
| `me_enable` | 入力 | 1 | 計算の許可。`ControlUnit` の `in_cu_ena` につながる。`out_DONE` まで 1 を保つ |
| `in_sw_write_en` | 入力 | 1 | 探索窓メモリの書き込み許可 |
| `in_sw_write_addr` | 入力 | 10 | 探索窓メモリの書き込み番地（`$clog2(961)` = 10） |
| `in_sw_write_data` | 入力 | 8 | 探索窓メモリの書き込みデータ（画素） |
| `in_rb_write_en` | 入力 | 1 | 参照ブロックメモリの書き込み許可 |
| `in_rb_write_addr` | 入力 | 8 | 参照ブロックメモリの書き込み番地（`$clog2(256)` = 8） |
| `in_rb_write_data` | 入力 | 8 | 参照ブロックメモリの書き込みデータ（画素） |
| `out_min_SAD` | 出力 | 16 | SAD の最小値。`out_DONE` が 1 になる周期に確定し、リセットまで保持する |
| `out_DONE` | 出力 | 1 | 完了。一度 1 になるとリセットまで 1 のまま |

### 2.2 パラメータ

`MotionEstimationTop` のパラメータは、`DATA_WIDTH` = 8、`SW_MEMORY_DEPTH` = 961、`RB_MEMORY_DEPTH` = 256、`MAX_DATA_WIDTH` = 16、`PE_COUNT` = 16 である。この試行では既定値だけを使った。

値を変えても正しく動くとは考えにくい（**推定**）。`ControlUnit` のアドレスの刻み 31 と、PE ごとの `sw_mux` の表は、31×31 の探索窓と 16 個の PE を前提に直接書かれている。README の To Do にも「パラメータ化」が挙がっている。

## 3. 構成

### 3.1 第一階層

![MotionEstimationTop のブロック図](figures/MotionEstimationTop.svg)

| モジュール | 役割 | RTL |
|---|---|---|
| `SearchWindowMemory` | 探索窓。961 語 × 8 ビット。書き込み 1 ポート、読み出し 2 ポート、同期読み出し | `SearchWindowMemory.v` |
| `ReferenceBlockMemory` | 参照ブロック。256 語 × 8 ビット。同期読み出し | `ReferenceBlockMemory.v` |
| `ControlUnit` | 読み出し番地、PE の起動（`out_pe_ena`）、探索窓のポートの選択（`out_sw_mux`）を作る | `ControlUnit.v` |
| `Datapath` | 16 個の PE、`InstantMinComp`、`MinTrackerComp` | `Datapath.v` |

図は `rtlsim diagram` で RTL から自動で作った。番号付きの線の内訳は図の下の凡例にある。

### 3.2 Datapath の内部

![Datapath のブロック図](figures/Datapath.svg)

図は横に長い（幅 6,373 px）ので、拡大して見る。

- `PE0` → `PE1` → … → `PE15` の鎖は `out_rb_mem`（8 ビット）で、参照ブロックの画素を 1 周期ずつ遅らせて次の PE に渡す。`PE15` の `out_rb_mem` は未接続である（`Datapath.v` 43 行目の末尾の空の接続）。
- 探索窓の 2 つの読み出しデータ（`in_sw_data1`、`in_sw_data2`）と `in_sw_mux`、`in_pe_ena` は、全 PE に入る（図の左の入力から各 PE への線）。
- 16 個の PE の `out_SAD` と `SAD_valid` が `InstantMinComp` に集まる。その出力が `MinTrackerComp` に入り、`MinTrackerComp` がトップの出力を作る。

| モジュール | 役割 | 主なレジスタ |
|---|---|---|
| `ProcessingElements`（PE0〜PE15） | 参照ブロックの画素と探索窓の画素の差の絶対値を、256 周期にわたって累積する | `pe_counter`（8 ビット）、`registered_accumulate_in`（16 ビット）、`out_SAD`（16 ビット）、`out_SAD_valid`、`out_rb_mem`（8 ビット） |
| `InstantMinComp` | 組み合わせ回路。PE15 の `SAD_valid` が 1 の周期に、16 個の `out_SAD` の最小値を出す | なし |
| `MinTrackerComp` | 最小値を保持し、valid の回数を数え、完了を出す | `reg_min_SAD`（16 ビット）、`SAD_valid_counter`（9 ビット）、`out_final_min_SAD`、`out_DONE` |

### 3.3 ControlUnit の内部

![ControlUnit のブロック図](figures/ControlUnit.svg)

`ControlUnit` には子のインスタンスがなく、6 個の `always`（フリップフロップ）だけでできている。このため、図はグルー論理の箱 1 つになる。中身は [7 章](#7-アドレス生成controlunit) で説明する。

## 4. メモリとデータの置き方

- 探索窓の番地 = 行 × 31 + 列（行、列は 0〜30、番地は 0〜960）。
- 参照ブロックの番地 = 行 × 16 + 列（行、列は 0〜15、番地は 0〜255）。
- これは元リポジトリの `testbench/testcase/min_SAD.py` が使う `reshape(31, 31)`、`reshape(16, 16)`（行優先）と同じである（**確認済み**）。参照ブロックの各番地に番地そのものを書き、探索窓には番地の下位 8 ビットと上位ビットを 2 回の実行に分けて書いた（タグ付きデータ）。各 PE が組にした 2 つの画素の番地を波形から復元し、行と列の対応を確かめた。
- 書き込みは `write_en` = 1 の周期のクロックで行う。`write_en` = 1 の間、読み出しデータのレジスタは更新されない（`SearchWindowMemory.v` 15〜23 行目、`ReferenceBlockMemory.v` 16〜23 行目）。
- 読み出しは同期式である。番地を出した周期の終わりのエッジでデータを取り込み、次の周期に出す（**確認済み**、[w3](#83-w3-pe-の順次起動と参照ブロック画素の受け渡し)）。
- メモリの中身はリセットで消えない。

## 5. 使い方

元リポジトリのテストベンチ `testbench/ME_tb.v` と同じ順序で駆動する。この試行のテストベンチ（`tb/tbkit.py` の `load_memories` と `run_until_done`）もこの順に従う。下の表の tick は、リセットを入れた周期を 0 とする周期の番号である。

| tick | 操作 |
|---|---|
| 0 | `in_rst` = 1、2 つのメモリの `write_en` = 1、番地 0、データ 0 |
| 1〜961 | `in_rst` = 0。探索窓に番地 0〜960 を 1 周期に 1 語ずつ書く。参照ブロックにも同時に、tick 1〜256 で番地 0〜255 を書く |
| 257 | 参照ブロックの `write_en` = 0（`ME_tb.v` は番地を +1 して 8 ビットで 0 に戻った後に下げる） |
| 962 | 探索窓の `write_en` = 0（番地は 961 = 0x3C1 で止まる） |
| 964 | `me_enable` = 1（`ME_tb.v` は書き込み終了から 2 周期待つ） |
| 5078 | `out_DONE` = 1 を見て `me_enable` = 0 にし、`out_min_SAD` を読む |

- `me_enable` を上げてから `out_DONE` が 1 になるまでは 4114 サイクルで、`ME_tb.v` の `process_counter` と同じ数え方である（**確認済み**）。リセットからでは 5078 サイクル（32 ns 周期で 162.5 µs）かかる。
- `ME_tb.v` との違い: `ME_tb.v` では、リセット解除からファイルの読み込み開始まで 49 周期ある。その間も `write_en` = 1、番地 0、データ不定で書き続ける。番地 0 は読み込みの最初に正しい値で上書きされるので、結果には影響しない（**推定**）。この試行のテストベンチはこの 49 周期を省いた。また、`ME_tb.v` のクロック周期は 10 ns である。
- `me_enable` は `out_DONE` まで 1 に保つ。途中で 0 にすると結果が壊れる（**確認済み**、[9.1](#91-途中で-me_enable-を-0-にすると結果が壊れる)）。
- 2 回目の計算の前には `in_rst` が必要である（**確認済み**、[9.2](#92-2-回目の計算にはリセットが必要)）。

## 6. 計算の割り当てとスケジュール

この章の列の番号は、`me_enable` を上げた周期を 0 とする（[8.1](#81-チャートの読み方)）。

### 6.1 PE と候補位置の対応（確認済み）

256 周期の区切りを「ブロック」と呼び、ブロック b = 0〜15 とする。PE k はブロック b で、位置 (dy, dx) = (k, b) の SAD を計算する。結果は列 257 + k + 256·b に `out_SAD_valid` = 1 として出る。

| | ブロック 0（dx = 0） | ブロック 1（dx = 1） | … | ブロック 15（dx = 15） |
|---|---|---|---|---|
| PE0（dy = 0） | 列 257 | 列 513 | … | 列 4097 |
| PE k（dy = k） | 列 257 + k | 列 513 + k | … | 列 4097 + k |
| PE15（dy = 15） | 列 272 | 列 528 | … | 列 4112 |

タグ付きデータで、各 PE が各ブロックで組にした画素の組を復元し、この対応を確かめた。11 ケースの PE ごとの SAD 表も、この対応で全探索の表と一致した。

### 6.2 1 ブロック（256 周期）の中の順序

- 参照ブロックは列ごとに読む。16 周期で 1 列（行 0〜15）を読み、次の列へ進む。16 列で 256 周期になる。ブロックごとに同じ順で読み直す。
- PE k は、参照ブロックの行 i を探索窓の行 i + k と組にする。ブロック b では、参照ブロックの列 c を探索窓の列 c + b と組にする。
- 参照ブロックの画素は、PE0 → PE1 → … と 1 周期ずつ遅れて渡る（`out_rb_mem`）。探索窓の 2 つの読み出しデータは全 PE に同時に配られ、各 PE は `sw_mux` でポート 1 か 2 を選ぶ（[7.2](#72-探索窓の-2-つの読み出しポートと-sw_mux)）。
- まとめると、PE k が列 n で使うデータは、参照ブロックが `RB[rb_read_addr(列 n − 1 − k)]`、探索窓が `SW[sw_read_addr1 または 2(列 n − 1)]` である。
- PE k は列 k + 1 から動き出す（`pe_ena` の bit k が 1 になる）。`pe_counter` は列 n で (n − k − 1) mod 256 になる。ブロック b の累積は列 k + 1 + 256·b 〜 k + 256 + 256·b の 256 周期である。
- `pe_counter` = 0 の周期に累積をやり直し、`pe_counter` = 255 の周期の終わりのエッジで、累積値を `out_SAD` に取り込み、`out_SAD_valid` を 1 周期だけ 1 にする（`ProcessingElements.v` 64〜107 行目）。

### 6.3 最小値の選択と完了

- `InstantMinComp` は PE15 の valid（`SAD_valid[15]`）だけを見る（`InstantMinComp.v` 17 行目）。この周期には、PE0〜PE15 の `out_SAD` がすべて同じブロックの値になっている。PE k がブロック b の値を出すのは列 257 + k + 256·b ≤ 272 + 256·b で、次の更新は列 272 + 256·b より後だからである。このため、16 個の最小値がブロック b の最小値になる。
- valid でない周期の `InstantMinComp` の出力は、`in_SAD0`（PE0 の `out_SAD`）そのままである（**確認済み**、[w5](#85-w5-ブロック境界と-sad-の確定)）。
- `MinTrackerComp` は、valid の周期に、新しい値が `reg_min_SAD` 以下なら置き換え、`SAD_valid_counter` を 1 増やす（`MinTrackerComp.v` 22〜56 行目）。
- `SAD_valid_counter` = 16 で valid でない周期の終わりのエッジで、`out_DONE` = 1、`out_final_min_SAD` = `reg_min_SAD` になる。`out_final_min_SAD` がトップの `out_min_SAD` である。
- `reg_min_SAD` のリセット値は、`20'hFFFFF` を 16 ビットに切った 0xFFFF である（**確認済み**、w5）。SAD の最大は 255 × 256 = 65280（0xFF00）なので、1 回目の valid で必ず置き換わる。

### 6.4 所要サイクル

4114 = 16 + 16 × 256 + 2 である（**確認済み**）。

- 16: PE15 が動き出すまでの遅れ。PE15 は列 16 から累積を始める。
- 16 × 256: 16 ブロック。PE15 の最後の valid は列 4112 に出る。
- 2: `MinTrackerComp` の 2 段。`SAD_valid_counter` が列 4113 で 16 になり、`out_DONE` が列 4114 で 1 になる。

16 個の PE × 4096 周期 = 65,536 回の差分計算は、256 位置 × 256 画素と等しい。最初の 16 周期と最後の 2 周期を除き、全 PE が毎周期働く。

## 7. アドレス生成（ControlUnit）

### 7.1 レジスタの動き

`out_sw_read_addr2` を除き、どのレジスタも `me_enable`（`in_cu_ena`）= 1 の周期のエッジだけで更新される。RTL の条件は「その周期の `cu_counter` の値」で書かれているため、チャートでは 1 列後に結果が現れる。

| レジスタ | 動き | `ControlUnit.v` |
|---|---|---|
| `cu_counter`（13 ビット） | 1 ずつ増える。`me_enable` = 1 が続く間、列の番号と同じ値になる | 39〜48 行目 |
| `out_pe_ena`（16 ビット） | `(out_pe_ena << 1) + 1`。列 n では下位 n ビットが 1 で、列 16 で 0xFFFF になり、以後そのまま | 138〜147 行目 |
| `out_rb_read_addr`（8 ビット） | 毎周期 +16（同じ列の次の行）。`(cu_counter + 1) % 16 == 0`（0 を除く）の周期は、`rb_row_index`（次の列）を読み込む | 52〜80 行目 |
| `rb_row_index`（5 ビット、リセット値 1） | 次に読む参照ブロックの列。列の切り替えごとに +1、15 の次は 0 | 同上 |
| `out_sw_read_addr1`（10 ビット） | 毎周期 +31（探索窓の次の行）。`cu_counter % 16 == 15` の周期は `new_frame_control + rb_row_index`（探索窓の列 dx + 次の列の行 0）、`cu_counter % 256 == 255` の周期は `new_frame_control`（新しい dx の列の行 0） | 85〜113 行目 |
| `new_frame_control`（4 ビット） | 今の横ずれ dx。`cu_counter % 256 == 254` の周期に +1 | 同上 |
| `port2_triggered` | `cu_counter == 13` の周期に 1 になり、以後 1 のまま | 108〜110 行目 |
| `out_sw_read_addr2`（10 ビット） | `port2_triggered` = 1 なら毎周期更新する。`me_enable` を見ない。`(cu_counter + 2) % 16 == 0` の周期は `out_sw_read_addr1 + 31`、それ以外は +31 | 117〜134 行目 |
| `out_sw_mux`（16 ビット） | PE ごとのポートの選択（7.2） | 152〜361 行目 |

注:

- `rb_row_index` は名前に row（行）とあるが、行優先の配置では「列」の番号を持つ。参照ブロックを列ごとに読むためである。
- 59 行目の `out_rb_read_addr == RB_MEMORY_DEPTH` は、8 ビットの値を 256 と比べている。この条件は成り立たないので、この分岐は使われない（RTL から明らか）。

### 7.2 探索窓の 2 つの読み出しポートと sw_mux

PE k は探索窓の行 k〜k + 15 を使う。行 0〜15 はポート 1、行 15〜30 はポート 2 から読む。

- ポート 1 は、列 16m〜16m + 15 で、探索窓の列 dx + m の行 0〜15 を読む。
- ポート 2 は、列 16m + 15〜16m + 30 で、同じ探索窓の列の行 15〜30 を読む。
- 列 16m + 15 では、2 つのポートが同じ番地（行 15）を読む（**確認済み**、[w4](#84-w4-列の切り替えと-2-つの読み出しポート) の列 15 と 31）。RTL でも、`cu_counter % 16 == 14` の周期に、両方の番地が同じ値（`out_sw_read_addr1` + 31）になる。

`sw_mux` = 1 はポート 1、0 はポート 2 を選ぶ（`ProcessingElements.v` 30〜35 行目）。チャートの列 n で見ると、各 PE がポート 2 を選ぶ列は次のとおりである（**確認済み**、w4。PE0 と PE3〜PE14 は RTL から）。

| PE | ポート 2 を選ぶ列 | 理由 |
|---|---|---|
| PE0 | なし（常にポート 1） | 行 0〜15 だけを使う |
| PE1 | n mod 16 = 1 | 行 16 だけをポート 2 から読む |
| PE k（2〜14） | n mod 16 ∈ {0, 1, …, k} | 行 16〜15 + k の k 周期に、2 つのポートが同じ番地を読む n mod 16 = 0 の 1 周期が加わる |
| PE15 | すべての列（常にポート 2） | 行 15〜30 だけを使う |

PE k（2〜14）にある余分な 1 周期では、どちらのポートを選んでも同じデータになるので、結果に影響しない。11 ケースの PE 表がすべて一致したことも、これと矛盾しない。

### 7.3 読み出し番地の範囲（確認済み）

リポジトリのテストケースで、`out_DONE` までの読み出し番地を調べた。

- 参照ブロックは 0〜255。
- ポート 1 は 0〜495（行 15、列 30）。
- ポート 2 は 0〜960（行 30、列 30）。

探索窓の深さ 961 を超える番地はない。`ControlUnit` の入力はクロック、リセット、`me_enable` だけなので、番地の列はデータに依らず、どのケースでも同じである。

## 8. タイミングチャート

### 8.1 チャートの読み方

- 図は WaveJSON（`wavejson/*.json`）を `rtlsim.wavejson_to_svg` で描いた SVG（`timing/*.svg`）である。同じ WaveJSON を WaveDrom 3.8.0 でも描き、9 枚すべてで描画が成功し、図中の文字（信号名、値、列の番号、見出し）が完全に一致した（`results/round3/crosscheck_r3.json`）。WaveDrom との違いは見た目だけで、信号名の色（WaveDrom は青）と、データの枠の端の描き方である。また、w6〜w8 の下の長い説明文は、WaveDrom では右端で切れるが、この SVG では全文が出る。
- 列 n は、エッジ n とエッジ n + 1 の間の周期である。値はエッジ n + 1 の直前のものを使う。同じ列に、エッジ n + 1 で取り込まれる入力と、エッジ n で更新されたレジスタが並ぶ（`src/rtlsim/api.py` の `export_wavejson`）。このため、列 n の値から計算された結果は、列 n + 1 のレジスタに現れる。
- 列の番号の付け方は 2 通りある。
  - w1、w2、CLI の図: tick の番号（リセットを入れた周期が 0）。
  - w3〜w8: `me_enable` を上げた周期（tick 964）を 0 とする番号。`me_enable` = 1 が続く間は `cu_counter` と同じ値になる。
- バスの値は 16 進数である。

チャートの信号名と RTL の信号名の対応:

| チャートの名前 | RTL の信号（トップからの階層名） |
|---|---|
| `cu_counter`、`rb_row_index`、`new_frame_control`、`port2_triggered` | `ControlUnit.<同じ名前>` |
| `pe_ena`、`sw_mux`、`rb_read_addr`、`sw_read_addr1`、`sw_read_addr2` | `ControlUnit.out_<名前>` |
| `rb_read_data`、`sw_read_data1` | トップの `out_rb_read_data`、`out_sw_read_data1`（メモリの読み出しデータ） |
| `PEk.rb_in`、`PEk.sw_mux` | `Datapath.PEk.in_rb_data`、`Datapath.PEk.in_sw_mux` |
| `PEk.pe_counter`、`PEk.SAD_valid`、`PEk.out_SAD` | `Datapath.PEk.pe_counter`、`Datapath.PEk.out_SAD_valid`、`Datapath.PEk.out_SAD` |
| `inst_min_SAD` | `Datapath.InstantMinComp.out_min_SAD` |
| `reg_min_SAD`、`SAD_valid_counter` | `Datapath.MinTrackerComp.<同じ名前>` |

### 8.2 w1 リセットとメモリへの書き込み / w2 書き込み終了から開始まで

![w1](timing/w1_reset_and_load.svg)

- 列 0 で `in_rst` = 1、列 1 から 0。
- 2 つのメモリの書き込みは同時に進む。列 1 で番地 0、列 2 で番地 1、… と 1 列に 1 語ずつ書く（探索窓の最初の画素は 0x37、参照ブロックは 0x14）。
- 列 0 の値（番地 0 にデータ 0）もエッジ 1 で書き込まれる。メモリの書き込みはリセットに関係なく動くからである。ただし、列 1 で同じ番地 0 に正しい値を書き直す。

![w2](timing/w2_load_end_to_start.svg)

- 探索窓の最後の書き込みは列 961（番地 0x3C0 = 960）で、列 962 から `in_sw_write_en` = 0 になる。参照ブロックの書き込みは tick 256（番地 255）で終わり、tick 257 から `in_rb_write_en` = 0 になっている。
- 2 周期あけて、列 964 で `me_enable` = 1 にする。
- 最初のエッジ 965 の後、`cu_counter`、`pe_ena`、`rb_read_addr`、`sw_read_addr1` が動き出す。

### 8.3 w3 PE の順次起動と参照ブロック画素の受け渡し

![w3](timing/w3_systolic_start.svg)

- `pe_ena` は列 1 で 0x1、列 2 で 0x3、… と 1 ビットずつ増え、列 16 で 0xFFFF になる。PE k は列 k + 1 から動く。
- `rb_read_addr` は 0, 0x10, 0x20, …, 0xF0（列 15）と 16 ずつ進み、参照ブロックの列 0 の行 0〜15 を読む。列 16 で 1（列 1 の行 0）に移る。
- `rb_read_data` は 1 列遅れて出る。列 n には、列 n − 1 の番地のデータが出る（例: 列 2 の 0x1B は番地 0x10 のデータ）。
- `PE0.rb_in` は `rb_read_data` そのものである。`PE1.rb_in` は 1 列、`PE2.rb_in` は 2 列遅れる（0x1B が列 2、3、4 の順に現れる）。
- `PE0.pe_counter` は列 2 で 1 になる（列 1 で動き出した結果）。`PE1.pe_counter` は 1 列遅れる。
- `sw_read_addr1` は 0, 0x1F, 0x3E, …, 0x1D1（列 15）と 31 ずつ進み、探索窓の列 0 の行 0〜15 を読む。列 16 で 1（探索窓の列 1）に移る。`sw_read_data1` も 1 列遅れて出る。

### 8.4 w4 列の切り替えと 2 つの読み出しポート

![w4](timing/w4_column_boundary.svg)

- `rb_row_index` は列 16 で 2、列 32 で 3 になる。`rb_read_addr` は列 16 で 1、列 32 で 2 を読み込み、そこから 16 ずつ進む。
- `port2_triggered` は列 14 で 1 になる。
- `sw_read_addr2` は、列 15 で 0x1D1（探索窓の列 0 の行 15。`sw_read_addr1` と同じ番地）になり、31 ずつ進んで、列 30 で 0x3A2（行 30）に達する。列 31 で 0x1D2（列 1 の行 15）を読み込み直す。
- `PE1.sw_mux` は列 17 と 33 だけ 0 になる。`PE2.sw_mux` は列 16〜18 と 32〜34、`PE8.sw_mux` は列 16〜24 と 32〜 で 0 になる。`PE15.sw_mux` は常に 0 である（7.2 の表と同じ）。

### 8.5 w5 ブロック境界と SAD の確定

![w5](timing/w5_block_boundary.svg)

- `new_frame_control`（dx）は列 255 で 0 から 1 になる。
- `sw_read_addr1` は列 255 で 0x1E0（探索窓の列 15 の行 15）、列 256 で 1（列 1 の行 0）になる。dx = 1 のブロックの読み出しが始まる。
- `PE0.pe_counter` は列 256 で 0xFF、列 257 で 0 になる。同じ列 257 に `PE0.SAD_valid` = 1 が出て、`PE0.out_SAD` = 0x52F1 になる。これが位置 (0, 0) の SAD である。
- valid は PE1 が列 258、PE14 が列 271、PE15 が列 272 に出る。
- `inst_min_SAD` は、PE15 の valid がない列では `PE0.out_SAD`（0x52F1）を出し、列 272 だけ 16 個の最小値 0x4FDE を出す。
- 列 273 で `reg_min_SAD` が 0xFFFF から 0x4FDE になり、`SAD_valid_counter` が 1 になる。

### 8.6 w6 16 回目の SAD 確定から out_DONE まで

![w6](timing/w6_done.svg)

- 列 4112 に PE15 の 16 回目の valid が出る。このブロック（dx = 15）の最小値 0x4FF2 は `reg_min_SAD`（0x4D38）より大きいので、`reg_min_SAD` は変わらない。
- 列 4113 で `SAD_valid_counter` が 0x10（16）になる。
- 列 4114 で `out_DONE` = 1、`out_min_SAD` = 0x4D38（19768）になる。元リポジトリの `min_SAD.txt` の `4D38` と同じである。
- テストベンチは列 4114 で `me_enable` を 0 にする。`cu_counter` は 0x1012（4114）で止まる。

### 8.7 w7 out_DONE の後も PE は止まらない

![w7](timing/w7_after_done.svg)

`me_enable` = 0 のまま、`out_DONE` から 249〜258 周期後（列 4363〜4372）を表示した図である。

- `cu_counter` は 0x1012 のまま止まっているが、`pe_ena` は 0xFFFF のままで、`PE0.pe_counter` は数え続ける。
- 列 4368 に PE15 の 17 回目の valid が出る。`inst_min_SAD` は 0x5DB2 で、`reg_min_SAD`（0x4D38）より大きいので、`reg_min_SAD` は変わらない。`SAD_valid_counter` は列 4369 で 0x11（17）になる。
- `out_DONE` = 1、`out_min_SAD` = 0x4D38 は変わらない。

### 8.8 w8 me_enable の一時停止

![w8](timing/w8_pause.svg)

`random_seed1` のケースで、列 1000〜1004 の 5 周期だけ `me_enable` = 0 にした図である。

- `cu_counter`、`sw_mux`、`rb_read_addr`、`sw_read_addr1` は列 1000〜1005 で止まり、列 1006 から再び進む。
- `pe_ena` は 0xFFFF のままなので、PE は止まらない。`PE0.pe_counter` と `PE15.pe_counter` は数え続ける。
- `sw_read_addr2` も止まらず、毎列 31 ずつ進む。列 1007 で 0x3D1（977）、列 1008 で 0x3F0（1008）と、探索窓の深さ 961 を超え、列 1009 で 10 ビットを超えて 0xF に戻る。

### 8.9 CLI で作ったトップのポートの図

![CLI](timing/cli_top_ports_done.svg)

`rtlsim run` で、リポジトリのテストケースのシナリオ（`scenarios/me_repo_testcase.json`）を再生し、トップのポートを tick 5072〜5081 で描いた図である。tick 5078 で `out_DONE` が 1 になり、`out_min_SAD` が 0x4D38 になる。同じ列で `me_enable` が 0 になる。

```powershell
# rtl_lite_sim のルートで実行する。<RTL> は 8 ファイルを下位から順に並べたもの（run_round3.py と同じ）
.\.venv\Scripts\python.exe -m rtlsim run <RTL> external_cases\motion_estimation\trial_20261224\scenarios\me_repo_testcase.json --top MotionEstimationTop --wavejson <出力.json> --wavejson-start 5072 --wavejson-end 5081 --wavesvg <出力.svg>
```

## 9. 使い方の制約と注意

### 9.1 途中で me_enable を 0 にすると結果が壊れる

`random_seed1` で、列 1000〜1004 に `me_enable` = 0 を入れた（w8）。

- 結果は 18917 で、期待値 19222 と違う（**確認済み**）。
- `out_DONE` は止めなかった場合と同じ tick 5078 に出た（**確認済み**）。PE と `MinTrackerComp` は `me_enable` を見ないので、完了の時刻は変わらない。
- 原因（**確認済み**）: 止まるのは `ControlUnit` のアドレス生成だけで、PE は数え続ける。このため、PE の `pe_counter` と `cu_counter` の位相が 5 周期ずれる（`PE0.pe_counter − cu_counter` の mod 256 が、停止前の 255 から停止後の 4 に変わる）。PE は止まっている間も同じ番地のデータを累積に加える。
- さらに、止まらない `sw_read_addr2` が探索窓の深さを超える。列 1007 の番地 977 と列 1008 の番地 1008 で読んだデータを、次の列でそれぞれ PE11〜15、PE12〜15 が累積に使う（**確認済み**、`pe_ena` と `sw_mux` から判定）。
- rtl_lite_sim は範囲外の読み出しを 0 として返す（`src/rtlsim/evaluator.py` 196 行目）。Verilog のシミュレータでは不定値 X になるはずである（**推定**）。したがって、18917 という値はシミュレータに依存する。ただし、位相のずれだけでも結果は壊れる。

### 9.2 2 回目の計算にはリセットが必要

- リセットせずに 2 回目の `me_enable` を上げると、`out_DONE` が 1 のままなので、0 サイクルで完了したように見え、1 回目の値 19222 が残る（期待値 19955、**確認済み**）。
- 2 回の間に `in_rst` を入れると、2 回目も正しい（19955、`me_enable` から 4114 サイクル、**確認済み**）。
- メモリはリセットで消えないので、データを変えない計算なら書き込みを省けるはずである（**推定**、未実行）。

### 9.3 out_DONE の後の動き

リポジトリのテストケースで、`out_DONE` の後に `me_enable` = 0 のまま 600 周期回した（**確認済み**）。

- `out_DONE` = 1、`out_min_SAD` = 19768 は変わらなかった。
- PE は動き続ける。`pe_ena` は 0xFFFF のままで、`PE0.pe_counter` は 17 から 105 まで進んだ（600 周期 mod 256）。`cu_counter` は 4114 で止まったままである。
- PE15 は列 4368 と 4624 に valid を出し、`SAD_valid_counter` は 17、18 と増えた。`reg_min_SAD` は 19768 のままだった。止まった番地で計算した値は、意味のない SAD である。
- `out_final_min_SAD` は `SAD_valid_counter` = 16 のときだけ更新されるので、出力は守られる。ただし、`SAD_valid_counter` は 9 ビットなので、さらに 512 回の valid（約 131,072 周期、31.25 MHz で約 4.2 ms）で 16 に戻る。そのとき、意味のない値で `reg_min_SAD` が小さくなっていれば、`out_min_SAD` が書き換わる可能性がある（**推定**、未実行）。結果を読んだら、早めにリセットするのが安全である。

### 9.4 その他

- 動きベクトルは出力しない（1 章）。同じ最小値が複数の位置にあっても区別できない。
- `out_DONE` を 0 に戻す手段はリセットだけである（`MinTrackerComp.v` 41〜56 行目）。

## 10. 検証結果

`run_tb.py 3` で、元の RTL（無修正）を 11 ケースで動かした。結果は `results/round3/tb_results.json` にある（**確認済み**）。

| ケース | データ | out_min_SAD | 期待値の位置 (dy, dx) | 一致 |
|---|---|---|---|---|
| repo_testcase | 元リポジトリの `testcase`（`min_SAD.txt` = 4D38） | 19768 | (3, 7) | 一致 |
| random_seed1 | 乱数 | 19222 | (0, 8) | 一致 |
| random_seed2 | 乱数 | 19955 | (15, 11) | 一致 |
| random_seed3 | 乱数 | 19194 | (0, 3) | 一致 |
| planted_dy0_dx0 | 乱数の探索窓の (dy, dx) の位置に、参照ブロックの各画素に ±2 以内の誤差を加えて埋め込む | 308 | (0, 0) | 一致 |
| planted_dy15_dx15 | 同上 | 313 | (15, 15) | 一致 |
| planted_dy0_dx15 | 同上 | 299 | (0, 15) | 一致 |
| planted_dy15_dx0 | 同上 | 302 | (15, 0) | 一致 |
| planted_dy9_dx4 | 同上 | 314 | (9, 4) | 一致 |
| constant_rb0_sw255 | 参照ブロック 0、探索窓 255 | 65280 | 256 位置すべて同じ値 | 一致 |
| constant_all5 | すべて 5 | 0 | 256 位置すべて同じ値 | 一致 |

- 全ケースで、PE が出した 256 個の SAD が、全探索の表と一致した。
- 全ケースで、`me_enable` から `out_DONE` まで 4114 サイクル、`out_DONE` は tick 5078 だった。
- 6.1 の対応（PE k、ブロック b ⇒ (dy, dx) = (k, b)）が、タグ付きデータで矛盾なく成り立った。
- 本体を改修する前に、作業用に書き換えた RTL（シム）でも同じ検証をした（R1）。元の RTL（R3）の波形全体（445 信号、5678 周期）は、シム版と完全に一致した（`results/round3/waveform_equivalence.json`、付録 C）。

## 11. 再現の手順

```powershell
# rtl_lite_sim のルートから
cd external_cases\motion_estimation\trial_20261224
..\..\..\.venv\Scripts\python.exe run_tb.py 3                # 約 4 分。tb_results.json、wavejson/、timing/、scenarios/
..\..\..\.venv\Scripts\python.exe run_round3.py              # 約 2 分。flow.json、figures/、CLI の図
..\..\..\.venv\Scripts\python.exe crosscheck_wavedrom.py --src wavejson --label r3 --round 3   # Microsoft Edge が必要
..\..\..\.venv\Scripts\python.exe run_round1.py              # シム（work/shim/）を作る。次の比較に必要
..\..\..\.venv\Scripts\python.exe waveform_equivalence.py    # 約 40 秒。シム版と元の RTL の波形の比較
```

- 元の RTL は、`rtl_lite_sim` と同じ階層の `third_party/Motion_Estimation_Hardware_Verilog` に置く。別の場所なら、環境変数 `ME_RTL_DIR` で指定する。
- `run_round3.py` を 2 回実行し、ブロック図 3 枚、CLI の WaveJSON と SVG、シナリオが、バイト単位で同じに再生成されることを確かめた。
- 波形全体の比較には、正規形の SHA-256（付録 C）を使う。

## 付録 A. rtl_lite_sim で扱うために改修したこと

元の RTL は、改修前の rtl_lite_sim では 8 ファイル中 7 ファイルが構文解析で止まった。次の 3 点を本体に加えた。

| 番号 | 書き方 | 改修 |
|---|---|---|
| M1 | `#(parameter A = 8, B = 961)` の 2 番目以降に `parameter` がない | ヘッダのパラメータ列挙で、`parameter` を省いた項目を受け付ける |
| M2 | ポート幅の `$clog2(...)` | `$clog2` を式として加える（定数評価と実行時評価） |
| M3 | 位置指定のポート接続、空の接続（`, )`） | 位置指定の接続を受け付け、空の接続は未接続にする |

`rtlsim classify` の判定（`results/round3/flow.json`）は、ファイル名から期待される役割と一致しないものがある。

| ファイル | 判定 | 実際の役割 |
|---|---|---|
| `SearchWindowMemory.v`、`ReferenceBlockMemory.v` | memory | メモリ |
| `ProcessingElements.v` | control | 演算（累積） |
| `InstantMinComp.v` | memory | 組み合わせの比較器 |
| `MinTrackerComp.v` | control | 最小値の保持と完了判定 |
| `ControlUnit.v` | datapath | 制御（アドレス生成） |
| `Datapath.v` | datapath | データパス |
| `MotionEstimationTop.v` | timing | トップ |

判定は信号名などからの経験則であり、この RTL では役割の目安にならない。

`rtlsim diagram` の所要時間は、`MotionEstimationTop` が 1.1 秒、`ControlUnit` が 1.1 秒だったのに対し、`Datapath`（ブロック 20、線 50）は 98.5 秒かかった。プロファイルでは、ほぼすべての時間が線の整列（`blockdiag.py` の `_ortho_align`。線の処理順を変えて 64 回試す）に使われていた。出力の図に問題はない。

## 付録 B. タイミングチャートを画像にする方法の検討

WaveJSON をプレビューできない環境でも読めるように、画像にする方法を 3 つ比べた。

| 案 | 長所 | 短所 |
|---|---|---|
| (a) WaveDrom をブラウザで描き、スクリーンショット（PNG）を撮る | 見た目は WaveDrom そのもの | 拡大に弱い。毎回ブラウザが必要 |
| (b) WaveDrom をブラウザで描き、SVG を取り出す | ベクター画像になる | 毎回ブラウザが必要。WaveDrom の SVG は共有の定義と CSS に頼るので、単独のファイルにするには加工が要る |
| (c) WaveJSON を SVG にする純 Python の描画を rtl_lite_sim に加える | 外部ツールが要らない。同じ入力から同じバイト列が出る。単体テストできる | WaveDrom の全機能は再現できない |

(c) を採り、`rtlsim.wavejson_to_svg` と、CLI の `rtlsim run --wavesvg` を加えた。対応する範囲は、`export_wavejson()` が出す記述を含む部分集合である。範囲外の記述はエラーにして、違う図を黙って出さないようにした。描画が正しいことは、(b) の仕組みで WaveDrom 3.8.0 と図中の文字を比べて確かめた（8.1）。

## 付録 C. 波形全体の SHA-256 について

R1 の記録では、シム版の波形全体の SHA-256 を `export_waveform_json()` の文字列から計算した。R3 で同じ計算をすると値が違ったので、原因を調べた（**確認済み**）。

- 各周期の変化を表す辞書のキー（信号名）の並びは、`src/rtlsim/api.py` でレジスタ名を集合（`set`）から作るため、Python の文字列ハッシュの種（`PYTHONHASHSEED`）で変わる。値は変わらない。
- 種 0、0、1、2 で同じ短い実行をすると、生の文字列の SHA-256 は 3 通りになった（同じ種では同じ値）。信号名の順に並べた正規形の SHA-256 は、1 通りだった。
- 同じプロセスでシム版と元の RTL を動かすと、`waveform()` と `pre_edge_waveform()` の中身は等しく、正規形の SHA-256 も同じ `a831fb87…85e5` だった（`waveform_equivalence.py`）。

このため、`run_tb.py` は正規形の SHA-256（`waveform_sha256_canonical`）を記録するように改めた。R1 の記録にある値（`d1429dcd…`）は、別のプロセスでは再現しない。
