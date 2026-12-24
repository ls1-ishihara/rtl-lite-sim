# 作業記録（時系列）: Motion_Estimation_Hardware_Verilog を rtl_lite_sim で扱う試行

対象は [yigitbektasgursoy/Motion_Estimation_Hardware_Verilog](https://github.com/yigitbektasgursoy/Motion_Estimation_Hardware_Verilog) の `rtl/` にある 8 ファイルである。
解析結果は [SPEC.md](SPEC.md) の 1 本にまとめた。この記録は、他者が同じ手順を追えるように実行順に並べたものである。

記録の決まり:

- 時刻は PowerShell の `Get-Date` で取得した日本時間（2026-12-24）である。時刻を取っていない作業は「時刻未記録」と書く。
- コマンドは `rtl_lite_sim` のルートから実行した形で書く。Python は `.venv\Scripts\python.exe` を使う。
- 「確認済み」は実行結果で確かめたことを指す。RTL を読んだだけの推定は「推定」と書き、実行で確かめた時点で更新する。
- 問題には番号を付ける。前回の Ethernet 試行の H1〜H13 と区別するため、今回は M1 から始める。
- 前回の記録では、PowerShell から標準入力で日本語を渡して文字化けした。今回の記録と文書は、ファイル編集ツールで UTF-8 のまま書く。

## 依頼と方針

### 10:50 依頼の受け付けと前回記録の確認

依頼は次の 3 点である。

1. `third_party/` に対象をクローンする。
2. この RTL のタイミングチャート図を生成し、1 つの仕様ドキュメントを作る。
3. 作業過程を時系列で記録する。

前回の Ethernet 試行（`external_cases/ethernet_udp/trial_20261223/`）の WORKLOG.md、SPEC.html、試行スクリプトを読み、同じ流れで進めることにした。前回の WORKLOG.md の 69〜205 行目は `?` に化けているが、同じファイルの 207 行目に注記と書き直しがあり、今回の作業には影響しない。

作業開始時の状態（10:50:45）:

- `rtl_lite_sim` は単独の Git リポジトリで、ブランチ `main`、HEAD は `af1a03e`。`origin/main` より 1 コミット先行している。
- `external_cases/ethernet_udp/trial_20261223/WORKLOG.md` に、前回の作業者による未コミットの追記（26 行）がある。今回はこの変更に触れない。

### 10:57 依頼者への確認

そのままの RTL で止まることを確かめた後（次の R1 を参照）、依頼者に 3 点を確認し、次の回答を得た。

- rtl_lite_sim 本体: 前回と同じく、シムで切り分けた後に本体を改修し、元の RTL で再実行する。
- 仕様ドキュメント: HTML ではなく Markdown の `SPEC.md` を 1 本作る。WaveJSON を作れることは確認済みなので、JSON をプレビューできない環境を考慮し、SVG などの画像として扱えないかを検討する。
- Git: コミットして push する。

## R0 準備

### 10:52 対象のクローン（確認済み）

```powershell
git clone https://github.com/yigitbektasgursoy/Motion_Estimation_Hardware_Verilog.git third_party\Motion_Estimation_Hardware_Verilog
```

ワークスペース直下（`rtl_lite_sim` と同じ階層）の `third_party` で実行した。`git clone` の進捗表示が stderr に出るため PowerShell は `NativeCommandError` と表示したが、10:52:40 にクローンは成功していた。

- HEAD は `7e98bef`（2024-06-17、`update testcase`）で、コミットは 27 件。
- ライセンスは MIT。RTL 本体はこのリポジトリへ複製しない。
- 構成: `rtl/` に 8 ファイル、`testbench/ME_tb.v`（Vivado 用）、`testbench/testcase/` に乱数データ生成と期待値計算の Python、`docs/` に報告書 PDF と図の PNG。

### 10:53 RTL と README の読解（推定）

README と RTL を読み、次のように推定した。

- 動き推定（Motion Estimation）の全探索ブロックマッチングである。16×16 画素の参照ブロックを、31×31 画素の探索窓の中で 16×16 通りにずらし、絶対差分和（SAD）の最小値を求める。
- `MotionEstimationTop` の下に、探索窓メモリ（961 語、読み出し 2 ポート）、参照ブロックメモリ（256 語）、制御部 `ControlUnit`、データパス `Datapath` がある。`Datapath` は 16 個の `ProcessingElements`（PE）、組み合わせの最小値選択 `InstantMinComp`、最小値の保持と完了判定 `MinTrackerComp` からなる。
- 参照ブロックの画素は PE0 から PE15 へ 1 サイクルずつ遅れて渡る（シストリック配列）。各 PE は 256 サイクルで 1 つの候補位置の SAD を累積する。
- 出力は最小 SAD の値 `out_min_SAD` と完了 `out_DONE` だけで、動きベクトル（最小となる位置）は出力しない。
- リセット `in_rst` は正論理の非同期リセットである。メモリは同期読み出しで、書き込み許可が 1 の間は読み出しを更新しない。

RTL の書き方で、rtl_lite_sim が対応していない可能性があるものを挙げた。

- `#(parameter A = 8, B = 961)` のように、2 番目以降のパラメータに `parameter` がない列挙
- ポート幅の `$clog2(...)`
- 位置指定のポート接続（`Mod inst(a, b, c);`）と、空の接続（`Datapath.v` の PE15 の末尾 `, )`）
- 組み合わせの `always @(*)` の中で配列（`in_SAD[0:15]`）へ代入し、`for` で読む書き方

### 10:54〜10:56 そのままの RTL で `classify` を実行（確認済み）

```powershell
.\.venv\Scripts\python.exe -m rtlsim classify ..\third_party\Motion_Estimation_Hardware_Verilog\rtl\<ファイル名>.v
```

8 ファイル中 7 ファイルが構文解析で止まり、`MinTrackerComp.v` だけが通った（control、確信度 0.74）。`parse_source` を直接呼んで最初のエラーを調べると、7 ファイルとも、ヘッダのパラメータ列挙の 2 番目の名前で `UnexpectedToken` になった（例: `ControlUnit.v` 5 行目の `SW_MEMORY_DEPTH`）。

### 10:58〜11:00 道具の確認、ベースライン、試行フォルダ（確認済み）

- 使える道具: Python 3.14.6、lark 1.3.1、Microsoft Edge。iverilog、Verilator、Yosys、GTKWave、Node.js、npm はない。このため、期待値は Python の参照モデルで作る。
- 既存テスト 16 ファイルを 10:59:06〜10:59:17 に実行し、すべて成功した。

```powershell
foreach ($t in Get-ChildItem tests\test_*.py) { .\.venv\Scripts\python.exe $t.FullName }
```

- 試行フォルダ `external_cases/motion_estimation/trial_20261224/` を作った。`common.py`（パスの解決）、`provenance.py`（出自の記録）、`.gitignore`（`work/` を管理外にする）を置いた。
- 11:00:19 に `provenance.py` で、クローンのコミット、8 ファイルの SHA-256、実行環境を `provenance.json` に記録した。

## R1 シムによる切り分け（本体は無改修）

### 11:01〜11:04 シムの作成

`shim/make_shim.py` に、元の RTL を作業用にだけ書き換える変換を 3 つ用意した。どの変換も行数を変えないので、エラーの行番号は元ファイルと一致する。書き換えたファイルは `work/shim/`（Git 管理外）に置く。

| 番号 | 対応していない書き方 | シムでの書き換え |
|---|---|---|
| M1 | `#(parameter A = 8, B = 961)` の 2 番目以降に `parameter` がない | 各項目の前に `parameter` を補う |
| M2 | `$clog2(定数式)` | パラメータの値から計算した整数に置き換える |
| M3 | 位置指定のポート接続と空の接続 | 子モジュールのポート順で `.名前(式)` に直す。空の接続は `.名前()` にする |

`run_round1.py` は、元の RTL に対する CLI（`classify` 8 回、`diagram`、`run`）の実行、ファイルごとの切り分け、8 モジュールそれぞれをトップにした展開、シムの書き出しを行い、`results/round1/asis_and_isolation.json` に記録する。

実行の失敗と対処:

1. 1 回目: M3 に必要なポート順を `port_orders_of` で取ろうとしたが、`Datapath.v` 自身がまだ位置指定接続を含むため解析できなかった。下位のモジュールから順に、シムを当てたテキストでポート順を取り直す方式に改めた。
2. 2 回目: CLI の子プロセスが cp932 で出力したエラーメッセージを UTF-8 として読み、`UnicodeEncodeError` になった。子プロセスの環境に `PYTHONIOENCODING=utf-8` を設定し、親の標準出力を `errors="replace"` にした。
3. 3 回目: 11:04:46〜11:04:53 に完走した。

### 11:04:53 切り分けの結果（確認済み）

- 元の RTL では、`classify` が 8 ファイル中 7 ファイルで失敗した（成功は `MinTrackerComp.v` のみ）。`diagram` と `run` も構文解析で止まった。
- 7 ファイルすべてで、最初に当たるのは M1 である。M2 は `SearchWindowMemory.v`、`ReferenceBlockMemory.v`、`ControlUnit.v`、`MotionEstimationTop.v` にある。M3 は `Datapath.v`（28 行目以降）と `MotionEstimationTop.v`（51 行目以降）にある。
- シムを当てると 8 モジュールすべてがトップとして展開できた。`MotionEstimationTop` は入力 9、出力 2、ネット 335、レジスタ 96、メモリ 3 である。
- `Datapath.v` の PE15 の末尾にある空の接続 `, )` は、`.名前()` にすれば未接続として扱われ、問題にならなかった。

この時点で、本体の改修が必要なのは M1〜M3 の 3 点だけで、意味解析（`always @(*)` 内の配列代入など）には問題がないと分かった。

### 11:09 短い試行（確認済み）

内部信号の名前が `ControlUnit.cu_counter`、`Datapath.PE3.registered_sw_data`、`Datapath.MinTrackerComp.SAD_valid_counter` のような階層名になることを確かめた。

リポジトリのテストケース（`testbench/testcase/`）を `ME_tb.v` と同じ順で書き込み、`me_enable` を上げて `out_DONE` を待った。

- `out_min_SAD` は 0x4D38（19768）で、`min_SAD.txt` の `4D38` と一致した。参照モデルでも最小は 19768、位置は (dy, dx) = (3, 7) である。
- `me_enable` を上げてから `out_DONE` が 1 になるまでのサイクル数は 4114 で、`ME_tb.v` の `process_counter` と同じ数え方である。
- 速度は 1 サイクルあたり約 2.2 ms。1 ケース（約 5,100 サイクル）が十数秒で終わるので、ケースを増やしても実行できると判断した。

### 11:09〜11:11 テストベンチの作成

- `tb/refmodel.py`: テストケースの読み込み（`hw` の 2 進ファイルを読み、`sw` の 10 進ファイル、`min_SAD.txt` と照合する）、SAD 表の計算、乱数・埋め込み・定数のケース生成。
- `tb/tbkit.py`: 入力を記録しながら駆動する `Bench`、`ME_tb.v` と同じ順の書き込み、`out_DONE` までの実行。記録した入力は、同じ値が 8 行以上続く区間を `set` と `tick` に縮めて、CLI 用のシナリオ JSON にする。
- `run_tb.py <round>`: 下記のケース、PE ごとの SAD 表、タグ付きデータによる対応付け、制約の確認、WaveJSON の窓 6 つの書き出しを行う。

### 11:11:47〜11:15:04 `run_tb.py 1` の実行（確認済み）

```powershell
cd external_cases\motion_estimation\trial_20261224
..\..\..\.venv\Scripts\python.exe run_tb.py 1
```

195.5 秒で完走し、`results/round1/tb_results.json` に記録した。

ケースの一致: 11 ケースすべてで `out_min_SAD` が参照モデルと一致した。

| ケース | 期待値（最小位置） | 結果 |
|---|---|---|
| repo_testcase | 19768 (3, 7) | 一致 |
| random_seed1〜3 | 19222 (0, 8) / 19955 (15, 11) / 19194 (0, 3) | 一致 |
| planted（最小を埋め込む） | 308 (0, 0) / 313 (15, 15) / 299 (0, 15) / 302 (15, 0) / 314 (9, 4) | 一致 |
| constant_rb0_sw255 | 65280（全 256 位置が同値） | 一致 |
| constant_all5 | 0（全 256 位置が同値） | 一致 |

- 全ケースで、各 PE が出す 256 個の SAD が参照モデルの表と一致した。
- タイミングは全ケースで同じだった。リセット後の書き込みは tick 1〜962、`me_enable` は tick 964、`out_DONE` は tick 5078、処理は 4114 サイクル。
- PE k の最初の `SAD_valid` は、`me_enable` から数えて e = 256 + k（256〜271）。PE15 は e = 271 + 256·b（b = 0〜15）に 16 回出て、e = 4113 で `out_DONE` が 1 になる。
- `out_DONE` の後に `me_enable` を 0 にして 600 サイクル回しても、`out_DONE` = 1、`out_min_SAD` = 19768 のまま変わらなかった。

タグ付きデータによる対応付け: 参照ブロックに画素番号、探索窓に番号を符号化した値を書き込み、PE の入力を追跡した。「ブロック b の PE k は、位置 (dy, dx) = (k, b) の SAD を 256 画素ぶん累積する」という仮説が、矛盾なく成り立った。参照ブロックは列方向に走査される（1 サイクルごとに行が 1 進む）。

制約の確認:

- 処理中（e = 1000）に `me_enable` を 5 サイクル 0 にすると、結果が誤る（期待 19222 に対して 18917）。`out_DONE` は止めない場合と同じ tick 5078 に出た。原因は、制御部のアドレス生成だけが止まり、PE の内部カウンタは止まらないためと推定した（R3 で RTL と波形を照合する）。
- リセットせずに 2 回目を始めると、`out_DONE` が 1 のままなので、即座に完了し（0 サイクル）、1 回目の値 19222 が残る（期待 19955）。
- 2 回の間にリセットを入れると、どちらも正しい。

リポジトリのテストケースの波形（全信号・全周期）の SHA-256 は `d1429dcd…e59733` である。R3 で元の RTL を同じ手順で動かし、この値と比べてシムと本体改修の結果が同じであることを示す。

（R3 での注記）この値は比較に使えないことが R3 で分かった。辞書のキーの並びがプロセスごとに変わるためである。代わりに、同じプロセスでの波形の比較と、正規形の SHA-256 で同等性を示した（「12:15〜12:22 波形の SHA-256 が一致しない原因」を参照）。

## R2 rtl_lite_sim 本体の改修

### 11:22:37〜11:26:51 M1〜M3 の改修

R1 で分かった 3 点を、`src/rtlsim/` の文法と解析に加えた。シムと同じ結果になるかは R3 で確かめる。

| 番号 | 改修 | 主なファイル |
|---|---|---|
| M1 | ヘッダのパラメータ列挙で `parameter` を省いた項目（`NAME = 式`）を受け付ける。Verilog-2001 と同じく、直前の項目の範囲と `integer` 指定を引き継ぐ。先頭で省いた場合は範囲なしとする | `grammar.lark`、`parser.py` |
| M2 | `$clog2(式)` を式（`Clog2` ノード）として加える。範囲・パラメータの定数評価と、実行時の評価（結果は 32 ビット。0 と 1 は 0）の両方に対応する | `ast_nodes.py`、`grammar.lark`、`parser.py`、`evaluator.py`、`elaborate.py`、`structure.py`、`classify.py` |
| M3 | 位置指定のポート接続を受け付ける。空の接続（`m u(a, , y)` や末尾の `, )`）は未接続にする。子モジュールのポート順への対応付けは展開時に行う（`Instance.resolve_connections`）。ポート数より多い接続と、名前付き接続との混在はエラーにする。ブロック図（`structure.py`）でも、位置指定の接続をポート名に対応付ける | `ast_nodes.py`、`grammar.lark`、`parser.py`、`elaborate.py`、`structure.py` |

対応しなかったもの: パラメータの位置指定上書き（`m #(8, 16) u(...)`）。今回の RTL では使われていない。

11:26 過ぎ（時刻未記録）に、元の RTL 8 ファイルを連結して読み込んだ（確認済み）。

- 構文解析が通り、パラメータが解決された。探索窓メモリのアドレスは 10 ビット、参照ブロックメモリは 8 ビット、`CU_COUNTER_WIDTH` は 13 である。
- `Datapath` の PE15 の位置指定接続は、末尾の空の接続を含めて `[…, SAD_valid[15], None]` と読まれた。
- `Simulator.load` の結果は入力 9、出力 2、ネット 335、レジスタ 96、メモリ 3 で、R1 のシム版と同じである。

### 11:27〜11:32:40 タイミングチャートを SVG にする方法の検討（開始時刻は未記録）

依頼者から、WaveJSON をプレビューできない環境を考えて、画像として扱えないかを検討するよう求められていた。次の 3 案を比べた。

| 案 | 長所 | 短所 |
|---|---|---|
| (a) WaveDrom を Edge で描き、スクリーンショット（PNG）を撮る | 見た目は WaveDrom そのもの | ラスター画像で拡大に弱い。毎回 Edge が必要。画面サイズで切れる |
| (b) WaveDrom を Edge で描き、DOM から SVG を取り出す | ベクター画像になる | 毎回 Edge が必要。WaveDrom の SVG は共有の定義（`defs`）と CSS に頼るため、単独のファイルにするには加工が要る |
| (c) rtl_lite_sim に、WaveJSON を SVG にする純 Python の描画を加える | 外部ツールが要らない。同じ入力から同じバイト列が出る。単体テストできる | WaveDrom の全機能は再現できない |

(c) を採り、(b) の仕組みを独立した照合に使うことにした。Node.js がないため、WaveDrom の CLI は使えない。

- `src/rtlsim/wavejson_svg.py` に `wavejson_to_svg(spec)` を作った（11:30:38 作成）。対象は `export_wavejson()` の出力を含む部分集合（クロック `p n P N`、論理値 `0 1 h l`、データ `= 2〜9`、`x`、`z`、`.`、`|`、空のレーン `{}`、`head`/`foot` の `text`・`tick`・`every`、`config.hscale`）である。対象外の記述（グループ、`node`/`edge` の矢印、`head.text` の装飾付き文字列、未知の文字など）は `ValueError` にして、違う図を黙って出さないようにした。
- 日本語の見出しが表示されるよう、フォント指定に Noto Sans CJK JP、Yu Gothic、Meiryo を入れた。データの値が枠に収まらないときは `textLength` で横に縮める。
- CLI の `run` に `--wavesvg <出力先>` を加えた（11:31:37）。`--wavejson-signals` などの指定は `--wavejson` と共用し、どちらか一方だけでも出力できる。`rtlsim` パッケージから `wavejson_to_svg` を公開した（11:32:00）。
- 11:32:40 に R1 の WaveJSON 6 枚を SVG にして、Edge のヘッドレスモードで PNG にした。日本語の見出しを含めて表示されることを目で確かめた。

### 11:34:16〜11:39:46 WaveDrom 3.8.0 との照合（確認済み）

`crosscheck_wavedrom.py` を作った。同じ WaveJSON を、上段に WaveDrom 3.8.0（Ethernet 試行で同梱した MIT ライセンスのファイル）、下段に `wavejson_to_svg` の SVG として並べた HTML を作り、Edge で次の 2 つを行う。

- `--dump-dom` で WaveDrom が描いた SVG を取り出し、両方の `<text>` の文字（信号名、データ値、周期番号、見出し）を多重集合として比べる。
- スクリーンショットを撮り、目で比べる（PNG は `work/crosscheck/` に置き、管理しない）。

```powershell
cd external_cases\motion_estimation\trial_20261224
..\..\..\.venv\Scripts\python.exe crosscheck_wavedrom.py --src work\wavejson_r1 --label r1_wavejson --round 2
..\..\..\.venv\Scripts\python.exe crosscheck_wavedrom.py --src crosscheck_samples --label features --round 2
```

経過:

1. 11:34:26 の 1 回目: R1 の 6 枚とも、WaveDrom の描画は成功し、文字は完全に一致した。ただし画像を比べると、右端の周期番号（例: 276）が図の外にはみ出して欠けていた。右の余白を周期番号の幅に合わせて広げ、WaveDrom と同じく周期番号を灰色にした。
2. 今回の 6 枚では使わない機能（`x`、`z`、`h`/`l`、`P`/`N`、`|`、色 3〜9、空のレーン、長いラベル、`every`）を確かめるため、`crosscheck_samples/features.json` を作った（11:36:01）。照合すると文字が一致しなかった。WaveDrom は `every` を「番号が every の倍数の境界だけに番号を付ける」と解釈するが（同梱の JavaScript で `(h+l)%every!=0` を確認）、自作の描画は「先頭から every 個おき」にしていた。また、WaveDrom は点線を全ての境界に引く。どちらも WaveDrom に合わせた（11:37:43）。
3. 11:39:11（features）と 11:39:46（R1 の 6 枚）の再実行で、7 枚すべてで描画が成功し、文字が完全に一致した。記録は `results/round2/crosscheck_features.json` と `results/round2/crosscheck_r1_wavejson.json` にある。

画像で残った違いは見た目だけである。WaveDrom は信号名が青で、データの枠の左右の端を開いて描く。`wavejson_to_svg` は信号名が黒で、端を閉じて描く。`verylonglabel` のように枠より長い値は、WaveDrom でははみ出すが、`wavejson_to_svg` では枠に収まる。

### 11:41:28〜11:42 テストの追加と全テスト（確認済み）

改修した動作にだけテストを足した。

- `tests/test_verilog_grammar_ext.py`
  - `test_header_params_without_keyword_and_clog2`: 範囲と `integer` の引き継ぎ、インスタンスごとの `$clog2` によるポート幅（3 ビットと 5 ビット）、実行時の `$clog2`（0→0、1→0、2→1、4→2、5→3、7→3）。
  - `test_positional_instance_connections`: 空の接続を含む位置指定接続のシミュレーション、ブロック図のポート分類（`wiring`/`const`/`logic`/`unconnected`）、ポート数超過と混在のエラー。
- `tests/test_phase8_waveform_export.py` の `test_wavejson_to_svg_draws_supported_subset`: 文字の順序（`every` を含む）、XML として正しいこと（`<&>` のエスケープ）、`x` の斜線、点線の数、対象外の記述 6 種のエラー。
- `tests/test_phase7_cli.py` の `test_cli_wavejson_output`: `--wavesvg` の出力と、エラー時に何も書き出さないこと。

全テスト（16 ファイル）と `waveform_viewer` の 21 件が成功した（所要 20 秒、時刻未記録）。

### 11:43:26〜11:44:43 既存のブロック図の回帰確認（確認済み）

位置指定接続の対応で `structure.py`（ブロック図の接続の読み取り）を変えたため、既存の試行のブロック図が変わらないかを `regress_r2.py` で確かめた。PicoRV32 の 3 枚（`block_diagram_trial_20261209` の作図設定を使う）と Ethernet UDP の 5 枚を作り直し、保存済みの SVG とバイト単位で比べる。

```powershell
..\..\..\.venv\Scripts\python.exe regress_r2.py
```

1. 11:43:36 の 1 回目は 7/8 だった。Ethernet の `ethernet` が、`io_buf` というモジュールがないため `KeyError` で止まった。Ethernet 試行の作図では、ベンダー固有セルを補う `stubs/io_buf.v` を一緒に渡していた。スクリプトの指定漏れなので、stub を加えた。
2. 11:44:30 の 2 回目は 8/8 がバイト単位で一致した。記録は `results/round2/regress_diagrams.json` にある。

### 気付いた点（未修正）

どちらも今回の改修前からある動作で、今回の目的には影響しないため直していない。

- `diagram` に未定義のモジュールを含む RTL を渡すと、`KeyError: 'io_buf'` の Python トレースバックがそのまま出る（`structure.py` の `extract_scope`）。改修前の HEAD にも同じ行がある。
- 構文エラーのとき、`diagram` のメッセージ本文の行番号は連結後の通し番号（例: `line 64`）で、括弧内の `ファイル:行` だけが元ファイルの行番号になる。`classify` は lark のトレースバックをそのまま出す。

### 11:45:29 README の更新

`README.md` に、M1〜M3 の構文、`--wavesvg` と `wavejson_to_svg`、この試行の SPEC.md と WORKLOG.md へのリンクを加えた。

## R3 元の RTL での再実行と文書化

### 11:46〜11:55 RTL の読み直しと `run_tb.py` の拡張（開始時刻は未記録）

本体の改修後は、元の RTL をそのまま読み込める。R1 と同じ `run_tb.py` を、引数 3（`common.design_paths(3)` が元の RTL を指す）で使うことにした。RTL を行番号付きで読み直し、仕様書で説明すべき点を洗い出して、`run_tb.py` に次を加えた。

- タイミングチャートを WaveJSON（`wavejson/`）と SVG（`timing/`）の両方で書き出す。SVG は R2 で作った `wavejson_to_svg` で描く。
- 窓を 2 つ追加: w7（`out_DONE` の後も PE が動き続ける区間）、w8（`me_enable` の一時停止）。
- `after_done_activity`: `out_DONE` の後に 600 サイクル回したときの PE と `MinTrackerComp` の動き。
- `pause_analysis`: 一時停止の前後で、`cu_counter` と PE の `pe_counter` の位相差、止まる番地と止まらない番地を表にする。
- `address_range`: 読み出し番地の範囲と、深さ 961 を超えた番地のデータを PE が累積に使うか。
- `compare_with_round1`: R3 の WaveJSON を R1 のもの（`work/wavejson_r1/`）と比べる。

11:55:04 に、元の RTL 8 ファイルがそのまま読み込めることを確かめた。

### 11:55:15〜12:11:37 `run_tb.py 3` の実行（3 回）

```powershell
cd external_cases\motion_estimation\trial_20261224
..\..\..\.venv\Scripts\python.exe run_tb.py 3
```

1. 11:55:15〜11:58:43 の 1 回目は完走した。12:01 に出力を点検し（`work/check_r3.py`）、次の 3 点を直した。
   - `pause_analysis` がエッジ後の値を読んでいたため、チャートと列が 1 つずれていた。チャートと同じく、エッジ直前の値（`pre_edge_waveform()`）を使うようにした。
   - `address_range` が深さ 961 を超える番地を報告した。超えたことだけでは結果への影響が分からないので、範囲を `out_DONE` までの列に限り、そのデータを PE が実際に累積に使うか（`pe_ena` と `sw_mux` で判定）まで調べるようにした。
   - チャートの下の説明文は R1 では「列の番号 = その周期の cu_counter の値」だった。`me_enable` = 0 の間は `cu_counter` が止まるので、w7 と w8 ではこの説明が合わない。「列の番号 = me_enable を上げてからのエッジ数（me_enable=1 が続く間は cu_counter と同じ値）」に直した。
2. 12:02:57〜12:06:45 の 2 回目は、`address_range` が波形の最後の周期の次を読もうとして `KeyError` で止まった。存在しない周期は読まないようにし、12:07 に `work/check_r3b.py` で一時停止のケースだけを流して確かめた。
3. 12:07:40〜12:11:37 の 3 回目で完走した（236.7 秒）。

結果（確認済み、詳細は SPEC.md の 6、9、10 章）:

- 11 ケースすべてで `out_min_SAD` と PE ごとの SAD 表が参照モデルと一致した。値は R1 と同じである。
- タグ付きデータの対応付け（PE k、ブロック b ⇒ (dy, dx) = (k, b)）も R1 と同じく成り立った。
- 読み出し番地は、参照ブロックが 0〜255、探索窓のポート 1 が 0〜495、ポート 2 が 0〜960 で、深さを超えなかった。
- 一時停止では、`sw_read_addr2` だけが `me_enable` を見ずに進み続け、深さを超えた番地（977、1008）のデータを PE11〜15 が累積に使う。`PE0.pe_counter − cu_counter`（mod 256）は 255 から 4 に変わった。R1 で「推定」とした原因（制御部だけが止まり、PE は止まらない）を、RTL と波形で確かめた。
- `out_DONE` の後も PE は動き続け、PE15 は列 4368 と 4624 に valid を出した。`SAD_valid_counter` は 17、18 と増えたが、`out_min_SAD` は変わらなかった。
- `wavejson_vs_round1`: R1 と共通の 6 窓で、信号の値と見出しはすべて同じ。違いは説明文（w3〜w6）だけである。

列の番号について: R1 の記録の「e」（例: PE k の最初の valid が e = 256 + k、`out_DONE` が e = 4113）は、`me_enable` を上げた tick を基準にしたエッジの番号（e = tick − 964 − 1）である。SPEC.md とチャートの列の番号は e + 1 になる（PE k の最初の valid は列 257 + k、`out_DONE` は列 4114）。

### 12:11:51〜12:13:53 CLI の流れ（`run_round3.py`、確認済み）

```powershell
..\..\..\.venv\Scripts\python.exe run_round3.py
```

`classify` 8 回、`diagram` 3 回（`MotionEstimationTop`、`Datapath`、`ControlUnit`）、`run` 1 回を CLI で実行し、`results/round3/flow.json` に記録した。すべて終了コード 0 だった。

- `run` は、`run_tb.py` が書き出したシナリオ（`scenarios/me_repo_testcase.json`）を再生して PASSED になり、`out_DONE` の前後のトップのポートを WaveJSON と SVG に書いた。
- `classify` の判定は、ファイルの役割と合わないものが多い（例: `ProcessingElements` が control、`InstantMinComp` が memory、`MotionEstimationTop` が timing）。判定は信号名などからの経験則で、この RTL では目安にならない。SPEC.md の付録 A に表を載せた。
- `diagram` は `Datapath` だけが 97.3 秒かかった（他は約 1 秒）。原因は 12:32 に調べた（後述）。

### 12:15〜12:22 波形の SHA-256 が一致しない原因（確認済み）

R3 の `run_tb.py` が記録した波形の SHA-256（`b7e24884…`）は、R1 の `d1429dcd…` と違った。シムと本体改修で結果が違うのか、記録の方法の問題かを切り分けた。

1. 12:14〜12:17（`work/sha_diff*.py`）: 同じプロセスでシム版と元の RTL を動かすと、`waveform()` は Python のオブジェクトとしても JSON としても等しく、`signal_info()` も等しかった。一方、同じ RTL でもプロセスを変えるたびに SHA-256 が変わった。
2. 原因: `src/rtlsim/api.py` は、レジスタの名前の集合（`set`）から `self._regs` を作る。`export_waveform_json()` は各周期の変化を辞書のまま `json.dumps` するので、キーの並びが Python の文字列ハッシュの種（`PYTHONHASHSEED`）で変わる。値は変わらない。
3. 12:18:19〜12:19:13（`work/sha_seed.py`）: 種を 0、0、1、2 にして同じ短い実行をすると、生の SHA-256 は種 0 の 2 回が同じで、種 1、2 はそれぞれ別の値になった。キーを並べ替えた正規形（`sort_keys=True`）の SHA-256 は 4 回とも同じだった。

対処（本体は変えない）:

- `run_tb.py` に `canonical_waveform_sha256()` を加え、記録の項目を `waveform_sha256_canonical` に改めた（12:19:27）。
- `waveform_equivalence.py` を作った（12:20:01）。R1 のシム版と R3 の元の RTL を同じプロセスで動かし、`waveform()`、`pre_edge_waveform()`、`signal_info()` を比べる。さらに、子プロセスを種 0、0、1、2 で起動し、生と正規形の SHA-256 を比べる。
- 12:20:18〜12:20:59 と、項目名を `first_register_keys` に直した後の 12:21:19〜12:21:58 に実行した。結果（`results/round3/waveform_equivalence.json`）: 5678 周期、445 信号で、3 つとも完全に一致した。正規形の SHA-256 はどちらも `a831fb87…85e5`、同じプロセスでの生の SHA-256 もどちらも `6fe009d6…` だった。種を変えた実行では、生の値が 3 通り、正規形が 1 通りで、先頭のレジスタ名も種ごとに違った。

R1 の `d1429dcd…` は別のプロセスで計算したもので、再現できない。本体の改善案（未実施）: `api.py` で `reg_targets` を並べ替えてから `self._regs` を作れば、生の JSON もプロセスに依らず同じになる。今回の改修の範囲外なので、記録だけにした。

### 12:20:19〜12:24:45 `run_tb.py 3` の 4 回目（確認済み）

記録の項目を変えたので、`waveform_equivalence.py` と並行して再実行した（264.7 秒）。結果の値は 3 回目と同じで、`tb_results.json` には `waveform_sha256_canonical` = `a831fb87…85e5` が入り、古い `waveform_sha256` はなくなった。

### 12:22:24〜12:23:07 ブロック図の目視確認

`figures/` の 3 枚を Edge のヘッドレスモードで PNG にして（`work/figshots/`）、読めることを確かめた。`MotionEstimationTop` と `ControlUnit` はそのまま読める。`Datapath` は幅 6,373 px と横に長いが、PE0 → … → PE15 の `out_rb_mem` の鎖と、全 PE から `InstantMinComp` → `MinTrackerComp` へ集まる線が読み取れる。`ControlUnit` は子のインスタンスがないため、`always`（フリップフロップ）6 個をまとめたグルー論理の箱 1 つになる。

### 12:24:58〜12:25:55 R3 のチャートと WaveDrom の照合（確認済み）

```powershell
..\..\..\.venv\Scripts\python.exe crosscheck_wavedrom.py --src wavejson --label r3 --round 3
```

9 枚（w1〜w8 と CLI の図）すべてで、WaveDrom 3.8.0 の描画が成功し、図中の文字が完全に一致した（`results/round3/crosscheck_r3.json`）。スクリーンショットを全部見た。違いは R2 と同じく見た目だけで、加えて、w6〜w8 の長い説明文が WaveDrom では右端で切れた（`wavejson_to_svg` は全文を出す）。

### 12:30:09〜12:32:11 `run_round3.py` の再実行（確認済み）

再実行の前後で、ブロック図 3 枚、CLI の WaveJSON と SVG、シナリオの SHA-256 を比べ、6 ファイルとも同じだった。`Datapath` の `diagram` は今回 98.5 秒だった。

### 12:32:27〜12:38:00 `Datapath` のブロック図が遅い原因（確認済み、未修正）

```powershell
$env:PYTHONPATH='src'
.\.venv\Scripts\python.exe -m cProfile -o <出力.prof> -m rtlsim diagram <RTL 8 ファイル> --top Datapath --out <出力.svg>
```

プロファイラ付きでは 332 秒かかった。ほぼすべてが `blockdiag.py` の `_ortho_align`（直交配線の線の整列）だった。

- `_ortho_align` は、線の処理順を変えて `_align_trial` を `ORTHO_TRIALS` = 64 回試す。
- 各試行で、`_DiffSystem.add`（差分制約の追加と、最長路の再計算）が呼ばれる。合計 11,462 回で、内部の集合とキューの操作が約 1.45 億回あった。

`Datapath` は PE 16 個に `in_sw_data1`、`in_sw_data2`、`in_sw_mux`、`in_pe_ena` が配られるので、線が 50 本と多く、試行 1 回の費用が大きい。出力の図には問題がない。今回の目的（タイミングチャートと仕様書）の範囲外なので直していない。改善するなら、試行回数を線の数に応じて減らすか、制約の再計算を差分だけにするのがよい。

### 12:35:33〜12:41:12 SPEC.md の作成と照合

SPEC.md を書き、本文の主張を RTL、結果の JSON、WaveJSON の値と 1 つずつ照らし合わせた。照合で見つけた誤りを直した。

- w7 の表示範囲を「`out_DONE` から 254〜258 周期後」と書いていた。正しくは 249〜258 周期後（列 4363〜4372）。
- `Datapath` の図の幅を、スクリーンショットの大きさ（6,413 px）で書いていた。SVG の幅は 6,373 px。
- 参照ブロックの書き込みの終わりを「tick 257」と書いていた。最後の書き込みは tick 256 で、tick 257 から `in_rb_write_en` = 0。
- 一時停止で深さを超えた番地を「その列で PE が使う」と読める書き方にしていた。データは次の列で使われる。

### 気付いた点（R3、未修正）

- 波形の JSON のキーの並びが `PYTHONHASHSEED` で変わる（`api.py`）。上記のとおり、並べ替えで直せる。
- 範囲外のメモリ読み出しは 0 を返す（`src/rtlsim/evaluator.py` 196 行目）。Verilog のシミュレータでは X になるはずなので、一時停止の結果の値（18917）はシミュレータに依存する。今回は「結果が壊れる」ことを示すのが目的で、値そのものには依らない。
- `diagram` が線の多いモジュールで遅い（上記）。
- `classify` の判定が、この RTL では役割と合わない（上記）。

## 仕上げ

### 12:43:57〜12:44:19 全テスト（確認済み）

既存と追加のテスト 16 ファイルと、`waveform_viewer` の 21 件がすべて成功した。

```powershell
foreach ($t in Get-ChildItem tests\test_*.py) { .\.venv\Scripts\python.exe $t.FullName }
.\.venv\Scripts\python.exe -m unittest discover -s waveform_viewer\tests -t .
```

### 12:45 コミット前の確認

- コミットするファイル（試行フォルダ、`src/rtlsim/`、`tests/`、`README.md`）に、ユーザー名や絶対パスが含まれないことを `git grep --cached` で確かめた。結果の JSON は `common.write_json` がパスを `<repo>` などに置き換えて書いている。
- `work/`（シム、スクリーンショット、プロファイルなど）は `.gitignore` で管理外にした。
- `external_cases/ethernet_udp/trial_20261223/WORKLOG.md` の前回の作業者による未コミットの変更は、今回のコミットに含めない。

### 12:45:29 コミット、12:45:45 push（確認済み）

- `b504b1c` "Analyze Motion_Estimation_Hardware_Verilog with timing charts and a spec"（62 ファイル）。本体の改修（M1〜M3、`wavejson_to_svg`、`--wavesvg`）、テスト、README、この試行フォルダを含む。
- `git push origin main` で `7b87204..b504b1c` を送った。作業開始時に未 push だった `af1a03e` も一緒に送られた。
- この記録の追記（コミットの記録）は、続く小さなコミットで送った。
