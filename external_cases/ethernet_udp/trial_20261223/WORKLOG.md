# 作業記録（時系列）: Ethernet-design-verilog を rtl_lite_sim で扱う試行

対象は [maxs-well/Ethernet-design-verilog](https://github.com/maxs-well/Ethernet-design-verilog) の v1.2 RTL（リポジトリ直下の 5 ファイル）である。
結論と問題の一覧は [REPORT.md](REPORT.md) にまとめた。この記録は、他者が同じ手順を追えるように実行順に並べたものである。

記録の決まり:

- 時刻は PowerShell の `Get-Date` で取得した日本時間である。時刻を取っていない作業は「時刻未記録」と書く。
- コマンドはリポジトリルート（`work_GitHubCopilot`）から実行した形で書く。Python は `.venv\Scripts\python.exe` を使う。
- 「確認済み」は実行結果で確かめたことを指す。RTL を読んだだけの推定は「推定」と書き、実行で確かめた時点で更新する。

## 計画段階（時刻未記録）

1. 依頼内容を、内容推定、ブロック図、内部信号を駆動できるテストベンチ、VCD、WaveDrom タイミングチャートの 5 項目に分けた。
2. GitHub 上で対象の README と RTL を読み、構成を把握した。`crc.v` だけは GitHub MCP で読めず（シンボリックリンク扱いのエラー）、raw.githubusercontent.com から取得した。
3. 依頼者に 4 点を確認し、次の回答を得た。
   - 内部信号の駆動: 上位では内部信号になるポートを持つモジュール（`ethernet` やサブモジュール）をトップにし、Python のテストベンチから駆動する。force/deposit 機能は追加しない。
   - rtl_lite_sim 本体: シムで一通り試した後に改善を実装し、シムなしで再実行する。
   - コミット: 現ブランチ `rtl-lite-sim-standalone` にローカルコミットする。push はしない。
   - VCD: .gitignore のとおり管理外とし、スクリプトで再生成する。

## R0 準備

### 14:48 作業開始と対象のクローン

- 作業開始時のリポジトリ状態: ブランチ `rtl-lite-sim-standalone`、HEAD は `080abfb`（2026-12-23 14:05、作者 `rtl-lite-sim-dev`）。
- `080abfb` は `rtl_lite_sim/` サブディレクトリに、ルートの `src/rtlsim` とは別系統の古い写しを追加している。今回はルートの `src/rtlsim` を使い、`rtl_lite_sim/` には手を付けない。
- 対象をクローンした。

```powershell
git clone https://github.com/maxs-well/Ethernet-design-verilog.git third_party\Ethernet-design-verilog
```

- クローン結果: HEAD は `add9465`（2019-07-26、コミット 6 件）。`git clone` の進捗表示が stderr に出るため、PowerShell では `NativeCommandError` と表示されたが、クローンは成功している。
- ライセンスは GPL-2.0 だった（計画段階では GPL-3.0 と推測していた）。RTL 本体はこのリポジトリへ複製しない。
- 直下の v1.2 と `hdl/` の v1.0 を SHA-256 で比べると、同一なのは `crc.v` だけだった。今回は直下の v1.2 を対象にする。

### 14:49 RTL の読み直し（推定）

ローカルの RTL を行番号付きで読み、計画段階の見込みを確かめた。計画段階で挙げていなかった点が 2 つある。

- `ethernet.v` の出力 `e_mdc` はどこからも駆動されていない。
- `ethernet.v` は先頭で `assign e_gtxc = e_rxc;` とし、`UDP_SEND_OPEN != 1` の generate 分岐でも `assign e_gtxc = 1'b0;` とする。この構成では `e_gtxc` が二重に駆動される。既定の `UDP_SEND_OPEN = 1` では問題にならない。

### 14:50 既存テストのベースライン

```powershell
$env:PYTHONPATH="src"
foreach ($t in Get-ChildItem tests\test_*.py) { .\.venv\Scripts\python.exe $t.FullName }
```

- 結果: 16 ファイルすべて成功した。
- 各ファイルは 0.6〜1.2 秒で終わった。PicoRV32 を使うテストは `ROOT_DIR.parent / "third_party"`（リポジトリの親フォルダ）を参照するため、この配置では対象が見つからず、何もせずに成功扱いになる。
- .gitignore のコメントは「外部クローンは隣のディレクトリ（`../third_party`）に置く」としている。依頼どおり `third_party/` をワークスペース直下に置いたため、この前提と合わない。回帰確認には別の手段が要る（R2 で扱う）。

### 14:51 試行フォルダと出自情報

- 試行フォルダ `external_cases/ethernet_udp/trial_20261223/` を作った。
- `stubs/io_buf.v` を置いた。`io_buf` は Quartus の IP で、対象リポジトリに含まれていない。8 ビットの素通しとして与える。
- `provenance.py` でクローン URL、コミット、ファイルの SHA-256、実行環境を `provenance.json` に記録した。

```powershell
cd external_cases\ethernet_udp\trial_20261223
..\..\..\.venv\Scripts\python.exe provenance.py
```

- 実行環境: Python 3.14.6、lark 1.3.1、Windows 11。iverilog、Verilator、Yosys、GTKWave、Node.js、pyslang は入っていない。このため期待値は Python の参照モデル（`zlib.crc32` と IPv4 ヘッダチェックサムの計算）で作る。

## R1 ??? rtl_lite_sim ???????

### 14:53 ????? RTL ? CLI ?????????

`run_round1.py` ???? RTL ???? `classify`?`diagram`?`run` ? CLI ????????????????????????? 1 ????????????????

```powershell
cd external_cases\ethernet_udp\trial_20261223
..\..\..\.venv\Scripts\python.exe run_round1.py
```

????? RTL ???5 ??????? 3 ????????????????????

| ?? | ?? | ?????? |
|---|---|---|
| `crc.v` | ????? 1 | `UnicodeDecodeError`?3 ???????? GB2312? |
| `udp_send.v` | ????? 1 | 67 ?? `localparam SUM_CNT = 5,` ???? |
| `udp_receive.v` | ????? 1 | 62 ?? `localparam PRE_CNT = 7 ,` ???? |
| `ethernet.v`?`ethernet_top.v` | ????? 0 | ?? |
| `diagram`?`run`??????? | ????? 1 | `crc.v` ? `UnicodeDecodeError` |

### 14:53?14:57 ??????????????

????????????????????????????????????????? 8 ???????? REPORT.md ???????

| ID | ?? | ??????? |
|---|---|---|
| H1 | `always @(posedge clk or negedge rst_n)` ??????????????????????????????? | `crc.v:58`?`udp_send.v:123`?`udp_receive.v:139` |
| H2 | `always @ (*)` ????????`@*` ??????? | `udp_send.v:131`?`udp_receive.v:147` |
| H3 | ? ANSI ???????`module crc (Clk, ...); input Clk;`???????? | `crc.v:10` |
| H4 | `localparam A = 1, B = 2;` ?????????? | `udp_send.v:67`?`udp_receive.v:62` |
| H5 | ?? `default: ;` ??????? | `udp_send.v:218`?`udp_receive.v:241` |
| H6 | ??????? `\` ????????Quartus ??????? | `udp_receive.v:123` |
| H7 | ???? UTF-8 ????????GB2312 ????????? | `crc.v:3` |
| H8 | `io_buf`?Quartus ? IP?????? `ethernet` ??????? | `ethernet.v:241` |

H1 ????????????????????????????????`crc.v` ????? `crcrst` ?????????????????? 1 ?????????????????????????H2?H6 ????????????????????????????????? RTL ???????????

?????????????????? 2 ?????? 14:55 ? 14:56 ???????

- ????????? `^\s*` ?????????????????????`^[ \t]*` ?????
- ?? `\` ???? CRLF ???????????`\r?` ??????????

?????? 5 ??????????????`io_buf` ?????`stubs/io_buf.v`?????? `ethernet`?183 ???? `ethernet_top`?197 ????????????? `results/round1/asis_and_isolation.json` ?????

### 14:58 ?????? H9 ?????????

`ethernet` ????????? 0.093 ???????? 1 ??????????????? MAC ? IP ?????????????????????rtl_lite_sim ?????????? 32 ?????????????????`elaborate.py` ? `_flatten_into`??????? H9 ????

- H9: ?????? 32 ?????????48 ???? MAC ?????`SRC_MAC`?`DST_MAC`?`BROAD_MAC`???? 16 ???????`{IP_VERSION, ...}` ?????????????4 ???? `IP_VERSION` ? 32 ?????????????????????

H9 ? RTL ??????? rtl_lite_sim ???????R1 ?????????????????????????? 16 ???? 0 ??? MAC?`00003501fec0`???????????

### 14:58?15:10 ????????????????

??????? Python ????rtl_lite_sim ? `Simulator` ?????????????????????? `crc`?`udp_send` ????? `e_rxd`?`ethernet` ????????????????????????????

- `tb/ethref.py`: ????????????IPv4 ?????????? FCS?`zlib.crc32`???????
- `tb/tbkit.py`: ?????????? JSON ????? `Bench` ??WaveJSON ??? `wavejson_periods`?
- `tb/cases.py`: ??????????????????????`crc` ??? Python ? CRC ????????? `udp_send` ???`crc` ? 0 ??????????`udp_receive` ??? 6 ????`ethernet_top` ??????
- `run_tb.py`: ??????????? JSON?VCD????? JSON?WaveJSON ??????????? `rtlsim.runner.run_scenario_file` ? CLI ? `run` ???????? Python ??????????????????

?????? 3 ??????

- IP ????????????????? IP ??????????????? 0x45 ? 0x05?H9 ????????????????????????????????????????
- ??????????? `DF_rx` ???? 1 ???????????????? IP ???? 1 ? 1????????????????????????`equals`??????????????
- `ethernet_top` ???????????????????????? 2 ??????????????????????????????????

???????rtl_lite_sim ????????? H12 ??????

- H12: `waveform()` ? VCD ???????????? 1 ????????????????????????????????????????????????????????? 1 ???????? VCD ????????VCD ???????????????WaveJSON ?? `pre_edge_waveform()` ????? n ????? n ?????? n+1 ??????????????????????? n+1 ?????????????? n ??????????????????

### 15:10 ???????????????

```powershell
..\..\..\.venv\Scripts\python.exe run_tb.py --round 1
```

15:10:34 ?????15:10:48 ??????? 14 ???????????????????? `results/round1/summary.json` ? `tb_*.json` ?????

| ??? | ?? |
|---|---|
| ???????MAC `000a3501fec0`? | 70 ???????????? MAC ? `35 01 fe c0 00 00`?IP ??????? `05` ?????H9????? 0 ??????????? `DST_MAC` ? H9 ??????? |
| ???????MAC `00003501fec0`? | 16 ????????????????????? |
| `udp_send` ???CRC ??????? | ????????? 70 ?????????Python ? CRC ???? `crc.v` ????? |
| `udp_send` ???`crc` ? 0 ???? | FCS ? `ff ff ff ff` ????????????????????????? |
| `udp_send` ?????????? | ?? IP `c0a8b96f` ? IP ??????? `ffff` ????????? `fffe` ??? |
| `crc` ????? 64 ???? | 64 ???????? CRC ???????????????FCS ? zlib ??? `a1 a2 05 30` ???? |
| `udp_receive` ???MAC `000a3501fec0`? | ??????????????????????????`BROAD_MAC` ? H9 ??????? |
| `udp_receive` ???MAC `00003501fec0`? | ?????? 16 ??????????????????? `update` ? 1 ??????SFD ? FCS ??????????????FCS ? 0x55 ??????????????????? |
| `ethernet_top`?2300 tick? | 1054 ????????? 2 ???????3 ????????????? 16 ??????`busy` ? 1 ???? 1 ?????????? 4.6 ???? |

??????? FCS ??????????????????????????????????? CRC ???? 1 ??????? 2 ??????????????? `crc.v` ?????????????????????????????????? REPORT.md ????

????????`run_scenario_file`??? 8 ????????????????????????CLI ? `run` ????? VCD ??Python ???????????? VCD ??????

### 15:11 ??????????????

```powershell
..\..\..\.venv\Scripts\python.exe run_flow.py --round 1
```

15:11:34 ?????15:11:47 ??????`classify` ? 5 ??????????? 0?`diagram` ? 5 ??????? SVG ??????

| ????? | `classify` ??? | ???????? |
|---|---|---|
| `crc` | control???? 0.58? | ????? 33 |
| `udp_send` | datapath?0.85? | ????? 14 |
| `udp_receive` | control?0.80? | ????? 5 |
| `ethernet` | datapath?0.40? | ?????? 4?`io_inst`?`udp_s_inst`?`crc_inst`?`udp_r_inst`??????? 2???? 13 |
| `ethernet_top` | datapath?0.15? | ?????? 1?`e_inst`????? 2 |

`crc` ? XOR ?????? CRC ??????`enable` ??????? control ???????`classify` ?????????????????????????Ethernet ? UDP ?????????????????? H13 ????????? RTL ???????`classify` ?????????????

### 15:12 ???????????????????????????

????????????????????Edge ?????????? SVG ? PNG ????????

```powershell
& "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe" --headless=new --disable-gpu --hide-scrollbars --window-size=1840,740 "--screenshot=<???>.png" <SVG ? file URI>
```

`ethernet` ??? `udp_r_inst` ? `ethernet.v:367` ?????????? RTL ?? 184 ?????????????? `Path.write_text` ???????Windows ? `\n` ? `\r\n` ??????? `\r\n` ? `\r\r\n` ???????????????????????????????? 2 ?????`newline=""` ???????????????15:13:51 ??????????5 ??????????? RTL ?????????????

??? 15:14:07?15:14:25 ?????????15:14:25?15:14:35 ???????????????????????????????????? RTL ??????`udp_r_inst` ? `ethernet.v:184`??

### 15:15 ????????????????????

`make_timing_html.py` ?????WaveJSON ??????????????????????? `=` ??? `data` ??????????PicoRV32 ???????? WaveDrom 3.8.0 ??? `TIMING.html` ??????

```powershell
..\..\..\.venv\Scripts\python.exe make_timing_html.py --round 1
```

Edge ?????????? DOM ?????6 ????? `data-rendered="true"` ????????????????????????????? `--allow-file-access-from-files` ????????????????????`<script src>` ?????????????????????????????????????

????????????1 ??????????`T_AGAIN` ???? 32 ???? `crc` ??????????????`wavejson_periods` ?????? `hscale` ?????????? 2?3 ?????15:18:18?15:18:41 ???????? HTML ?????????????????????

## 15:20 記録の文字化けについての注記

上の「R1 現行の rtl_lite_sim でそのまま試す」の節（`?` が並ぶ部分）は、15:20 ごろに追記した際に文字化けした。PowerShell からパイプで Python の標準入力へ本文を渡したため、日本語がコンソールの文字コードで `?` に置き換わった。15:21 に文字化けした節を削除しようとしたが、記録の削除にあたるとして権限の確認で拒否された。このため文字化けした節は残し、同じ内容をこの下に書き直す。以降の追記は、ファイル編集ツールで UTF-8 のまま書き込む。

## R1 現行の rtl_lite_sim でそのまま試す（書き直し）

### 14:53 そのままの RTL で CLI を実行（確認済み）

`run_round1.py` は、元の RTL に対して `classify`、`diagram`、`run` を CLI で実行し、その後でエラー行に効く書き換え（シム）を 1 種類ずつ当てて次のエラーを探す。

```powershell
cd external_cases\ethernet_udp\trial_20261223
..\..\..\.venv\Scripts\python.exe run_round1.py
```

そのままの RTL では、5 ファイルのうち 3 ファイルが読み込みか構文解析で止まった。

| 対象 | 結果 | 最初のエラー |
|---|---|---|
| `crc.v` | 終了コード 1 | `UnicodeDecodeError`（3 行目のコメントが GB2312） |
| `udp_send.v` | 終了コード 1 | 67 行目 `localparam SUM_CNT = 5,` のカンマ |
| `udp_receive.v` | 終了コード 1 | 62 行目 `localparam PRE_CNT = 7 ,` のカンマ |
| `ethernet.v`、`ethernet_top.v` | 終了コード 0 | なし |
| `diagram`、`run`（全ファイル） | 終了コード 1 | `crc.v` の `UnicodeDecodeError` |

### 14:53〜14:57 エラーの切り分け（確認済み）

エラー行に効くシムを当てて再実行し、次のエラーを順に記録した。見つかった問題は次の 8 件である。番号は REPORT.md と共通にする。

| ID | 内容 | 最初に出た箇所 |
|---|---|---|
| H1 | `always @(posedge clk or negedge rst_n)` のような複数エッジの感度リスト（非同期リセット）を受け付けない | `crc.v:58`、`udp_send.v:123`、`udp_receive.v:139` |
| H2 | `always @ (*)` を受け付けない（`@*` は受け付ける） | `udp_send.v:131`、`udp_receive.v:147` |
| H3 | 非 ANSI のポート宣言（`module crc (Clk, ...); input Clk;`）を受け付けない | `crc.v:10` |
| H4 | `localparam A = 1, B = 2;` の列挙を受け付けない | `udp_send.v:67`、`udp_receive.v:62` |
| H5 | 空文 `default: ;` を受け付けない | `udp_send.v:218`、`udp_receive.v:241` |
| H6 | マクロ外の行末 `\` を受け付けない（Quartus は受け付ける） | `udp_receive.v:123` |
| H7 | ソースを UTF-8 だけで読むため、GB2312 のコメントで止まる | `crc.v:3` |
| H8 | `io_buf`（Quartus の IP）が無いため `ethernet` を展開できない | `ethernet.v:241` |

H1 のシムは非同期リセットを同期リセットへ変えるので、意味が変わる。`crc.v` のリセット `crcrst` は送信開始前の複数サイクルにわたって 1 なので、今回のテストでは解除後の動作に差は出ない。H2〜H6 のシムは意味を変えない。シムは行数を保つように作り、エラー行が元の RTL と一致するようにした。

切り分けの途中で、自作シムの不具合を 2 件直してから 14:55 と 14:56 に再実行した。

- 行頭を表す正規表現 `^\s*` が前の行の改行まで飲み込み、行数がずれた。`^[ \t]*` に直した。
- 行末 `\` の検出が CRLF の行に一致しなかった。`\r?` を許すように直した。

シム適用後は 5 ファイルとも構文解析を通り、`io_buf` のスタブ（`stubs/io_buf.v`）を加えると `ethernet`（183 信号）と `ethernet_top`（197 信号）を展開できた。結果は `results/round1/asis_and_isolation.json` に残した。

### 14:58 速度の確認と H9 の発見（確認済み）

`ethernet` の読み込みと展開は 0.093 秒だった。試しに 1 フレーム送らせたところ、送信元 MAC と IP の先頭バイトが期待と違った。原因を追うと、rtl_lite_sim はパラメータをすべて 32 ビット幅の信号として展開していた（`elaborate.py` の `_flatten_into`）。この問題を H9 とする。

- H9: パラメータが 32 ビットに切られる。48 ビットの MAC アドレス（`SRC_MAC`、`DST_MAC`、`BROAD_MAC`）は上位 16 ビットを失う。`{IP_VERSION, ...}` のように連結の中で使うと、4 ビットの `IP_VERSION` が 32 ビット幅として扱われ、ビット位置がずれる。

H9 は RTL の問題ではなく rtl_lite_sim の問題なので、R1 のテストベンチでは症状を記録し、受信側の確認には上位 16 ビットを 0 にした MAC（`00003501fec0`）を回避策として使う。

### 14:58〜15:10 テストベンチの作成（時刻未記録）

テストベンチは Python で書き、rtl_lite_sim の `Simulator` を直接操作する。上位から見ると内部信号になる `crc`（`udp_send` の入力）や `e_rxd`（`ethernet` の入力）を、サブモジュールをトップにして外から駆動する。

- `tb/ethref.py`: 期待値を作る参照モデル。IPv4 ヘッダチェックサムと FCS（`zlib.crc32`）を計算する。
- `tb/tbkit.py`: 入力の履歴をシナリオ JSON に変換する `Bench` と、WaveJSON を作る `wavejson_periods`。
- `tb/cases.py`: 各テスト。送信を受信へ直結するループバック、`crc` 入力を Python の CRC モデルで置き換える `udp_send` 単体、`crc` を 0 に固定する故障注入、`udp_receive` 単体の 6 ケース、`ethernet_top` の連続送信。
- `run_tb.py`: 全テストを実行し、結果 JSON、VCD、シナリオ JSON、WaveJSON を書き出す。シナリオは `rtlsim.runner.run_scenario_file` と CLI の `run` で再生し、波形が Python のテストベンチと一致するかを調べる。

作成中に次の 3 件を直した。

- IP チェックサムの桁上がりを起こす宛先 IP を探す処理が、バージョンバイト 0x45 と 0x05（H9 の症状）の両方を同時に満たそうとしていた。バージョンバイトごとに探すようにした。
- ループバックで受信した `DF_rx` が期待値 1 と一致したのは偶然だった（送信元 IP のビット 1 が 1）。一致したかどうかに加えて、どの値と等しいか（`equals`）を常に記録するようにした。
- `ethernet_top` の最初のバイトを取りこぼしていた。リセット解除の 2 サイクル後から記録していたためで、解除直後から記録するように直した。

この作業中に、rtl_lite_sim の波形表現について H12 を見つけた。

- H12: `waveform()` と VCD はクロックエッジ後の値を 1 行に記録し、その行には同じエッジの前に設定した入力も並ぶ。このため「入力を設定した次のエッジで出力が変わる」という 1 サイクルの遅れが VCD 上では見えない。VCD にはクロック信号も含まれない。WaveJSON では `pre_edge_waveform()` を使い、列 n に「エッジ n の後、エッジ n+1 の前の値」を置くことにした。こうすると、エッジ n+1 で取り込まれる入力と、エッジ n で更新されたレジスタが同じ列に並ぶ。

### 15:10 テストベンチの実行（確認済み）

```powershell
..\..\..\.venv\Scripts\python.exe run_tb.py --round 1
```

15:10:34 に開始し、15:10:48 に終わった（約 14 秒）。主な結果は次のとおりである。結果は `results/round1/summary.json` と `tb_*.json` に残した。

| テスト | 結果 |
|---|---|
| ループバック（MAC `000a3501fec0`） | 70 バイトを送信した。送信元 MAC が `35 01 fe c0 00 00`、IP の先頭バイトが `05` になった（H9）。受信は 0 バイトだった（受信側の `DST_MAC` も H9 で切れている） |
| ループバック（MAC `00003501fec0`） | 16 バイトを受信し、内容は送信データと一致した |
| `udp_send` 単体（CRC モデルで駆動） | ループバックと同じ 70 バイトを送信した。Python の CRC モデルは `crc.v` と一致する |
| `udp_send` 単体（`crc` を 0 に固定） | FCS が `ff ff ff ff` になった。内部信号を外から駆動できることを確かめた |
| `udp_send` 単体（桁上がりあり） | 宛先 IP `c0a8b96f` で IP チェックサムが `ffff` になった。正しくは `fffe` である |
| `crc` 単体（乱数 64 バイト） | 64 サイクルすべてで CRC レジスタが参照モデルと一致し、FCS は zlib と同じ `a1 a2 05 30` になった |
| `udp_receive` 単体（MAC `000a3501fec0`） | 全ケースで受信しなかった。ブロードキャストも捨てた（`BROAD_MAC` も H9 で切れている） |
| `udp_receive` 単体（MAC `00003501fec0`） | 通常ケースで 16 バイトを受信した。宛先ポート不一致でも `update` が 1 周期立った。SFD と FCS が壊れたフレームも受信した。FCS に 0x55 を含むフレームの直後のフレームを失った |
| `ethernet_top`（2300 tick） | 1054 バイトのフレームを 2 回送り切った（3 回目は途中）。フレーム間は 16 サイクルで、`busy` は 1 周期だけ 1 になった。所要時間は 4.6 秒だった（再実行では 6.5 秒で、実行ごとに変わる） |

送信フレームの FCS は、標準の計算とは一致せず、「最後のデータバイトを除いて計算し、FCS の 4 バイト目で CRC のビット 2 の代わりにビット 1 を使った値」と一致した。後半は `udp_send.v:336` の `~{crc[0], crc[1], crc[1], crc[3], ...}` によるもので、CRC のビット 1 とビット 2 が等しいときは値が変わらない。前半の原因は REPORT.md で扱う。

シナリオの再生（`run_scenario_file`）では 8 件すべてで波形が一致し、チェックもすべて通った。CLI の `run` で出力した VCD は、Python のテストベンチが出力した VCD と一致した。

### 15:11 分類とブロック図（確認済み）

```powershell
..\..\..\.venv\Scripts\python.exe run_flow.py --round 1
```

15:11:34 に開始し、15:11:47 に終わった。`classify` は 5 ファイルとも終了コード 0、`diagram` は 5 モジュールとも SVG を出力した。

| モジュール | `classify` の分類 | ブロック図の要素 |
|---|---|---|
| `crc` | control（確信度 0.58） | グルー論理 33 |
| `udp_send` | datapath（0.85） | グルー論理 14 |
| `udp_receive` | control（0.80） | グルー論理 5 |
| `ethernet` | datapath（0.40） | インスタンス 4（`io_inst`、`udp_s_inst`、`crc_inst`、`udp_r_inst`）、グルー論理 2、エッジ 13 |
| `ethernet_top` | datapath（0.15） | インスタンス 1（`e_inst`）、エッジ 2 |

`crc` は XOR だけでできた CRC 計算器だが、`enable` という名前から control と判定された。`classify` は一般的な分類と名前に基づく推定しか返さないため、Ethernet や UDP といった機能は分からない。この限界を H13 とする。内容推定は RTL を読んで行い、`classify` の結果は補助として使った。

### 15:12 ブロック図の目視確認と、シムの改行の不具合（確認済み）

ブラウザ操作のツールが使えなかったため、Edge のヘッドレスモードで SVG を PNG にして確認した。

```powershell
& "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe" --headless=new --disable-gpu --hide-scrollbars --window-size=1840,740 "--screenshot=<出力先>.png" <SVG の file URI>
```

`ethernet` の図で `udp_r_inst` が `ethernet.v:367` と表示されたが、元の RTL では 184 行目である。シムの書き出しに `Path.write_text` を使ったため、Windows で `\n` が `\r\n` に変わり、元の `\r\n` が `\r\r\n` になっていた。シミュレーション結果には影響しないが、行番号がほぼ 2 倍になる。`newline=""` を指定して書き出すように直し、15:13:51 にシムを作り直した。5 ファイルとも行数が元の RTL と一致することを確かめた。

続けて 15:14:07〜15:14:25 にテストベンチを、15:14:25〜15:14:35 に分類とブロック図を再実行した。テストの結果は変わらず、図の行番号は元の RTL と一致した（`udp_r_inst` は `ethernet.v:184`）。

### 15:15 タイミングチャートの描画確認（確認済み）

`make_timing_html.py` を作った。WaveJSON を検査し（レーンの長さがそろっているか、バスの `=` の数と `data` の数が一致するか）、PicoRV32 の試行で同梱した WaveDrom 3.8.0 で描く `TIMING.html` を出力する。

```powershell
..\..\..\.venv\Scripts\python.exe make_timing_html.py --round 1
```

Edge のヘッドレスモードで DOM を出力し、6 図すべてに `data-rendered="true"` が付くことを確かめた。最初にローカルファイルの制限を緩める `--allow-file-access-from-files` を付けたところ、権限の確認で拒否された。`<script src>` による読み込みは既定の設定でも動くので、このオプションを付けずに確認した。

スクリーンショットでは、1 周期しかない状態名（`T_AGAIN` など）や 32 ビットの `crc` の値が重なって読めなかった。`wavejson_periods` に横幅の倍率 `hscale` を加え、該当する図は 2〜3 倍にした。15:18:18〜15:18:41 にテストベンチと HTML を作り直し、ラベルが読めることを確かめた。

## R2 rtl_lite_sim 本体の改修

### 15:29 方針

15:29:58 に改修を始めた。R1 で見つけた問題のうち、本体（`src/rtlsim`）の不足である H1〜H7 と H9 を本体で直す。R1 の時点で番号を付けていなかった 2 件も、ここで番号を付ける。

- H10: PicoRV32 を使うテストは `third_party/` をリポジトリの親フォルダから探す。依頼どおりリポジトリ直下に置いたこの環境では、テストが何もせずに成功扱いになり、回帰を確かめられない（14:50 のベースラインで確認済み）。
- H11: rtl_lite_sim に WaveDrom 形式（WaveJSON）の出力がない。R1 では試行側の `tb/tbkit.py` の `wavejson_periods` で作った。

H8（`io_buf`）はベンダーの IP なので、本体では扱わずスタブを使い続ける。H10 は試行側の回帰スクリプトで補う。H12 と H13 は、本体の設計判断に関わるので REPORT.md で提案するだけにする。

### 15:30〜15:47 改修の内容（時刻未記録の作業を含む）

| ID | 対応 | 主な変更箇所 |
|---|---|---|
| H1 | 感度リストに `or` 区切りと `,` 区切りの複数エッジを許す。本体先頭の `if` 条件で参照する信号を非同期リセット、残る 1 つをクロックとみなし、判定できなければエラーにする。リセットが有効な間は、組み合わせ回路を評価するたびにリセット側の代入を反映する | `grammar.lark`、`parser.py`、`ast_nodes.py`、`api.py` |
| H2 | `always @(*)` を `always @*` と同じに扱う。属性 `(* ... *)` を読み飛ばす正規表現が `(*)` に一致しないようにした | `grammar.lark` |
| H3 | 本体のポート宣言（`input a;`、`output reg [7:0] b;`）の向きと幅をポートリストへ反映する。ポートリストにない名前の宣言はエラーにする | `grammar.lark`、`parser.py` |
| H4 | `parameter` と `localparam` の列挙を受け付ける。`integer` 型と範囲付きの宣言も受け付ける | `grammar.lark`、`parser.py` |
| H5 | 空文 `;` を受け付ける | `grammar.lark`、`parser.py` |
| H6 | 前処理で、マクロ定義以外の行の行末にある `\` を取り除く | `parser.py` |
| H7 | ソースを UTF-8（BOM 付きを含む）で読み、失敗したら Latin-1 で読む。改行は `\n` にそろえる。CLI、シナリオランナー、構造抽出の読み込みをこの関数に統一した | `source_io.py`（新規）、`__main__.py`、`runner.py`、`structure.py` |
| H9 | パラメータを宣言幅で展開する。範囲指定があればその幅、`integer` なら 32 ビット、どちらもなければ値の式の幅（サイズのない数値は 32 ビット）を使う。インスタンスで上書きしたときは、上書き値の式の幅を子モジュールへ渡す | `parser.py`、`ast_nodes.py`、`elaborate.py`、`structure.py` |
| H11 | `Simulator.export_wavejson()` と、CLI の `run` の `--wavejson` 系オプションを追加した。周期の定義は R1 の `wavejson_periods` と同じにした | `api.py`、`__main__.py` |

H1 の非同期リセットには制約が残る。シミュレータのクロックは従来どおり 1 系統で、`tick()` はクロック名とエッジの向きを見ない。リセットは `set()` だけでは反映されず、`eval()`、`tick()`、`load()` の中の評価で反映される。入力の初期値は 0 なので、負論理のリセットは `load()` の直後から有効になる。

H9 の幅の決め方は、Verilog の規格（範囲のないパラメータは、上書き後の最終的な値の型と幅を持つ）に合わせた。式の幅は既存の評価器の規則（連結は和、条件演算は大きい方）で求める。

### 時刻未記録 元の RTL での確認

シムを使わずに、元の RTL 5 ファイルと `io_buf` のスタブを読み込んだ。全モジュールの構文解析と展開が通った（確認済み）。

- `udp_send` の `IP_HEADER_LEN` は 4 ビット、`TTL` は 8 ビット、`SRC_MAC` は 48 ビットになった。
- `udp_receive` の `BROAD_MAC` と `DST_MAC` は 48 ビットになった。
- `ethernet_top` の読み込みと展開は約 0.1 秒で、非同期リセットを持つ always ブロックは 3 個あった。

### 時刻未記録〜15:47 テストの追加と既存テストの実行

変更した動作に対して、次のテストを既存のテストファイルに加えた。

- `tests/test_verilog_grammar_ext.py`: 非 ANSI ポート、パラメータの列挙、`always @(*)` と属性、空文、行末の `\`、非同期リセット（クロックなしで `eval()` だけで反映されること）、判定できない感度リストとポートリストにない宣言のエラー、パラメータの幅（範囲付き、範囲なし、上書き）、GB2312 と CRLF のソースの読み込み
- `tests/test_phase8_waveform_export.py`: `export_wavejson()` の周期の定義、範囲指定、ラベル、エラー
- `tests/test_phase7_cli.py`: `--wavejson` の出力と、未知の信号を指定したときの終了コード 1

途中で全テストを実行したとき、`test_phase7_cli.py` の `test_cli_subprocess_smoke` が失敗した。原因は改修ではなく、作業用のシェルに設定していた環境変数 `PYTHONIOENCODING=utf-8` だった。子プロセスが UTF-8 で出力し、親の `subprocess.run(text=True)` が cp932 で読もうとして `UnicodeDecodeError` になり、`stdout` が `None` になる。環境変数を外すと成功し、付けると `UnicodeDecodeError: 'cp932' codec can't decode byte 0x81` が出ることを 15:53 に確かめた。テストは既定の環境で実行する。

環境変数を外して 16 ファイルを実行し、すべて成功した（約 15 秒）。

### 15:48〜15:51 PicoRV32 での回帰確認（H10 の回避）

テストファイルを書き換えずに PicoRV32 系のテストを実行するため、`regress_rtlsim.py` を作った。読み込んだテストモジュールのパス定数をリポジトリ直下の `third_party/picorv32` に差し替えて全テスト関数を実行し、PicoRV32 試行（2026-12-09）のブロック図 3 枚を CLI で再生成して、保存済みの SVG とバイト単位で比べる。改修前と比べるため、`git archive HEAD src tests` で改修前の `src` と `tests` を `work/head` に展開した。

```powershell
cd external_cases\ethernet_udp\trial_20261223
..\..\..\.venv\Scripts\python.exe regress_rtlsim.py --label head --src work\head\src --tests work\head\tests
..\..\..\.venv\Scripts\python.exe regress_rtlsim.py --label r2
```

15:48:18 の初回は、改修前の側で 33 件中 9 件が失敗した。`work/head` に `examples/` と `external_cases/` が無いために起きたもので、スクリプトの不具合である。これらの入力フォルダもリポジトリの実体へ向けるように直し、15:49:16〜15:49:39 に再実行した。

| 対象 | テスト | ブロック図 3 枚 |
|---|---|---|
| 改修前（HEAD `080abfb`） | 33 件すべて成功 | すべてバイト単位で一致 |
| 改修後（R2） | 38 件すべて成功（追加した 5 件を含む） | すべてバイト単位で一致 |

テストが通っても、パラメータ幅の変更で波形が変わっている可能性がある。そこで `compare_picorv32_waveforms.py` で、PicoRV32 のシナリオ 2 本（リセット確認と `picorv32_ez_memory`）の波形を改修前後で全サイクル比べた（15:51:53 に完了、結果は `results/round2/picorv32_waveform_diff.json`）。

```powershell
..\..\..\.venv\Scripts\python.exe compare_picorv32_waveforms.py work\head\src ..\..\..\src
```

- 幅が変わった信号は 33 個だった。`ENABLE_*` などのパラメータ 22 個が 32 ビットから 1 ビットに、`TRACE_*` の 3 個が 32 ビットから 36 ビットに、状態定数 `cpu_state_*` の 8 個が 32 ビットから 8 ビットになった。
- 値が変わった信号は `TRACE_BRANCH`、`TRACE_ADDR`、`TRACE_IRQ` の 3 個だけだった。改修前は 32 ビットに切られて 0 になり、改修後は 36 ビットの `0x100000000`、`0x200000000`、`0x800000000` になった。PicoRV32 でも H9 が起きていたことになる。既定の構成ではトレース出力を使わないので、テストの結果には現れていなかった。
- それ以外の信号の値は、エッジ後の波形とエッジ直前の波形の両方で全サイクル一致した。

この確認の途中で、権限の確認により次の 3 件が拒否された。いずれも再試行していない。

- `docs/` の検索。このため `docs/design.md`、`docs/user_guide.md`、`docs/internal_development_history.md` は更新していない。変更点はルートの README.md に書いた。
- `third_party/picorv32/picorv32.v` の検索。`TRACE_*` の幅は、ソースではなくシミュレータの `signal_info()` で確かめた。
- `work/` に置いた一時スクリプトと中間ファイルの削除。`work/` は管理外なので、そのまま残した。

### 15:52 README の更新

ルートの README.md に、R2 で対応した構文、`--wavejson` 系オプション、`export_wavejson()` の例、この試行へのリンク、`regress_rtlsim.py` の使い方を書いた。

## R3 改修後の rtl_lite_sim で元の RTL を再実行

R3 ではシムを使わず、元の RTL 5 ファイルと `io_buf` のスタブだけを読み込む。スクリプトは R1 と同じもので、`--round 3` を付けて実行した。結果は `results/round3/` に、ブロック図は `figures/` に、WaveJSON は `wavejson/` に、タイミングチャートは `TIMING.html` に出力した。

### 15:55 テストベンチの実行（確認済み）

```powershell
cd external_cases\ethernet_udp\trial_20261223
..\..\..\.venv\Scripts\python.exe run_tb.py --round 3
```

15:55:21 に開始し、15:55:34 に終わった（約 13 秒）。R1 との違いは次のとおりである。

| テスト | R1（シムあり、H9 あり） | R3（元の RTL） |
|---|---|---|
| ループバック（MAC `000a3501fec0`） | 送信元 MAC が `35 01 fe c0 00 00`、IP の先頭バイトが `05` になった。受信は 0 バイトだった | 送信元 MAC は `00 0a 35 01 fe c0`、先頭バイトは `45` になり、IP チェックサム `796c` も標準の計算と一致した。16 バイトを受信し、内容は送信データと一致した。期待と違うのは FCS だけになった |
| ループバック（MAC `00003501fec0`） | 16 バイトを受信した | 受信は 0 バイトだった。受信側が宛先 MAC を 48 ビットすべてで比べるようになったためで、正しい動作である |
| `udp_send` 単体（桁上がりあり） | 宛先 IP `c0a8b96f` で `ffff` を送った | 先頭バイト 0x45 で探し直した宛先 IP `c0a8796f` で `ffff` を送った。正しくは `fffe` で、RTL の問題として残った |
| `udp_send` 単体（`crc` を 0 に固定） | FCS が `ff ff ff ff` になった | 同じ |
| `crc` 単体（乱数 64 バイト） | 参照モデルと一致した | 同じ |
| `udp_receive` 単体（MAC `000a3501fec0`） | 全ケースで受信しなかった | R1 の `00003501fec0` と同じ振る舞いになった。通常ケースとブロードキャストで 16 バイトを受信した。宛先ポート不一致でも `update` が 1 周期立った。SFD と FCS が壊れたフレームも受信した。FCS（`52 51 a2 55`）に 0x55 を含むフレームの直後のフレームを失った |
| `ethernet_top`（2300 tick） | 1054 バイトのフレームを 2 回送り切った | 同じ。フレーム間は 16 サイクル、`busy` は 1 周期で、IP チェックサムは `7593`（R1 は H9 の影響で `b593`）だった。所要時間は 4.7 秒だった |

送信フレームの FCS は、R3 でもすべて標準の計算と一致しなかった。「最後のデータバイトを除き、FCS の 4 バイト目で CRC のビット 1 を重ねて使った値」とは、全フレームで一致した。ループバック（MAC `000a3501fec0`）と `ethernet_top` では、CRC のビット 1 とビット 2 が偶然等しく、ビット 1 を重ねない計算とも一致した。桁上がりのケースと MAC `00003501fec0` のケースでは、ビット 1 を重ねる計算とだけ一致した。このため `udp_send.v:336` の不具合は R3 でも確かめられた。

シナリオの再生では、8 件すべてでエッジ後の波形とエッジ直前の波形が Python のテストベンチと一致し、チェックもすべて通った。CLI の `run` で出力した VCD も、Python のテストベンチの VCD と一致した。

タイミングチャート用の WaveJSON 6 本は、R2 で追加した `Simulator.export_wavejson()` で作った。R1 の `tb/tbkit.py` の `wavejson_periods` で作った WaveJSON と比べ、6 本とも一致した（`summary.json` の `equal_to_tbkit_wavejson_periods` が `true`）。

### 15:57 分類とブロック図（確認済み）

```powershell
..\..\..\.venv\Scripts\python.exe run_flow.py --round 3
```

15:56:58 に開始し、15:57:20 に終わった。`classify` は 5 ファイルとも終了コード 0 で、分類と各スコアは R1 と同じだった。`diagram` の出力した SVG 5 枚は、R1（行数を保つシムを当てた RTL）の SVG とバイト単位で一致した。図中の行番号は元の RTL と一致する（`udp_r_inst` は `ethernet.v:184`）。

### 15:57 タイミングチャートの出力（確認済み）

```powershell
..\..\..\.venv\Scripts\python.exe make_timing_html.py --round 3
```

15:57:21 に終わった。6 図とも、レーンの長さとバスのデータ数の検査で問題は見つからなかった（`all_valid` が `true`）。

### 15:58〜15:59 描画の確認（確認済み）

15:58:26〜15:58:38 に、Edge のヘッドレスモードで `TIMING.html` の DOM と、`TIMING.html` と `figures/ethernet.svg` のスクリーンショットを出力した。

- DOM では 6 図すべてに `data-rendered="true"` が付き、SVG が 6 個できていた。
- スクリーンショットは 2 枚とも失敗した（終了コード 13、`Multiple targets are not supported in headless mode.`）。`Start-Process` の `-ArgumentList` は空白を含む引数を引用符で囲まないため、保存先のパスがフォルダ名の空白で分かれた。R1 の 15:16 にも同じエラーが出ていた（`work/round1/timing_png.err`）。
- 15:59 に、`&` で Edge を直接呼び出し、`"--screenshot=<出力先>"` を引用符で囲んで再実行し、2 枚とも出力できた（`work/round3/timing.png`、`work/round3/ethernet.png`）。

スクリーンショットで見た内容は次のとおりである。

- `eth_tx_start` の `e_txd` は `d5` の後に `0`、`a`、`35`、`1` と続き、MAC `00 0a 35 01 ...` を正しく送っている。
- 幅がスクリーンショットの 1400 ピクセルを超える 4 図（最大は `eth_tx_data_fcs` の 3220 ピクセル）は、右側が切れていた。`eth_tx_data_fcs` ではタイトルと注記が見えなかった。`TIMING.html` は図の枠に `overflow:auto` を指定しているので、ブラウザでは横にスクロールして読める。HTML の問題ではない。
- `udp_receive` の状態名 `R_FIHISH`（`udp_receive.v:73`）は、RTL の綴りのままである（FINISH の誤記と考えられる）。

`ethernet` のブロック図は R1 と同じで、4 つのインスタンスとグルー論理、13 本のエッジが読める。ポートはすべて「その他ポート」に分類された（H13）。

### 16:03 記録からローカルパスを除く（確認済み）

共有する前に、管理対象にするファイルを検索したところ、`results/` の JSON 6 本に、CLI の標準出力として利用者名を含むローカルの絶対パスが残っていた（`results/round1/flow.json`、`results/round1/summary.json`、`results/round2/regress_head.json`、`results/round2/regress_r2.json`、`results/round3/flow.json`、`results/round3/summary.json`）。

- `common.py` の `write_json` と `regress_rtlsim.py` の書き出しで、リポジトリルートのパスを `<repo>` に置き換えるようにした。
- 既存の 6 本も同じ置き換えを 16:03:33 に当てた。R1 の結果は改修前の本体で作ったもので、作り直せないため、パス以外は変えていない。
- 置き換え後、試行フォルダの管理対象ファイルに利用者名とローカルパスが残っていないことを検索で確かめた。

### 16:06 CLI だけで VCD と WaveJSON を出力（確認済み）

`udp_receive` 単体のテストは、Python のテストベンチでは VCD を出力していない。保存したシナリオから CLI だけで VCD と WaveJSON を作れるかを、16:06:56〜16:06:57 に確かめた。

```powershell
$env:PYTHONPATH="src"
.\.venv\Scripts\python.exe -m rtlsim run third_party\Ethernet-design-verilog\udp_receive.v external_cases\ethernet_udp\trial_20261223\scenarios\udp_receive_wrong_port.json --top udp_receive --vcd external_cases\ethernet_udp\trial_20261223\work\round3\cli\udp_receive_wrong_port.vcd --wavejson external_cases\ethernet_udp\trial_20261223\work\round3\cli\udp_receive_wrong_port.wave.json --wavejson-signals "e_rxdv,rxd,state,cnt,update,data_o" --wavejson-start 52 --wavejson-end 60 --wavejson-hscale 3
```

終了コード 0 で、シナリオのチェックはすべて通った。出力した WaveJSON は、`wavejson/rx_wrong_port_pulse.json` と全レーンの波形が一致した。違いは 2 点で、CLI には状態名を付けるオプションがないため `state` が数値（`7`、`5`、`0`）で表示され、タイトルがシナリオ名になる。

### 16:10 REPORT.md を作成し、記載を結果と照合（確認済み）

16:10 に、共有用のまとめとして [REPORT.md](REPORT.md) を作成した。その後、記載を結果ファイルと RTL に照らして、次の誤りを直した。

- RTL の行番号が 1〜2 行ずれていた 5 箇所を直した。`udp_receive.v` では `rx_total_len` が 96 行、`DF` が 98 行、`flag_dat_idle` が 127 行、`rxer` の判定が 157〜158 行、データ出力の `always` が 284 行で、`ethernet.v` の `crc_inst` は 163〜171 行である。
- 改修したファイル数を「本体 9」と書いていたのを、`git diff --stat` の結果（既存の 12 ファイル: 本体 8、テスト 3、README）に合わせた。新規の `source_io.py` の行数も、実際の 18 行に直した。
- シナリオの再生数を「8 本」と書いていたのを 7 本に直した。`results/round3/summary.json` の `replay` は 8 項目あるが、1 項目は CLI の実行である。
- `ethernet_top` の `busy` は、`busy_high_cycles` が `[1073, 2143]` で、フレームの切れ目ごとに 1 周期ずつ 1 になっていた。「1 周期だけ」という書き方を改めた。
- R3 の結果表に、宛先 MAC `00003501fec0` のループバックで受信しなかった結果を加えた。受信側の MAC `000a3501fec0` と上位 16 ビットが違うので、正しい動作である。
- 再現手順の CLI のコマンドに、16:06 と同じオプションを付けた。16:16 に REPORT.md の記載のまま実行し、終了コード 0 になることを確かめた。

照合の途中で、RTL の問題を 1 件追加した（REPORT.md の No.12。推定）。`udp_receive.v:46` と `udp_receive.v:48` で、出力 `src_mac` が 49 ビット、`src_port` が 17 ビットで宣言されている。最上位ビットは常に 0 で、`ethernet.v:98`、`ethernet.v:100` の 48 ビットと 16 ビットのポートへつなぐときに捨てられるので、動作には影響しない。

文章は japanese_writing_rules/ の writing_rules.md（v1.1）に沿って見直した。16:14 にスクリプト（`work/check_style.py`）で点検し、該当した 3 文を書き直した。このスクリプトは、表とコードを除く本文から、読点が 4 個以上の文と 80 字を超える文を抜き出す。道具名を並べた 1 文（iverilog など 5 つ）は並列の読点なので残した。

### 16:15 コミット前の確認（確認済み）

- 16:15:34 に `tests/` の 16 ファイルを実行し、すべて成功した。
- `git diff --stat` は 12 ファイル、545 行の追加、39 行の削除だった。
- 試行フォルダ、`src/`、`tests/` の未管理ファイル 65 本を一覧で確かめた。`work/` と `__pycache__` は含まれていない。利用者名とローカルパスが残っていないことも検索で確かめた。

### 16:18 ローカルにコミット（確認済み）

16:18:10 に、ブランチ `rtl-lite-sim-standalone` へコミット `3438653` を作った。対象は 77 ファイル（変更 12、新規 65）で、プッシュはしていない。依頼者の作業ではない未管理のフォルダ（`japanese_writing_rules/` など）はコミットに含めていない。

### 16:19 文長と読点を計測して REPORT.md を手直し（確認済み）

REPORT.md の本文を、japanese_writing_rules/ の evaluation_report.md と同じ数え方で計測した。表、見出し、コードブロックは除き、コードの文字列は数えて、空白は除いた。16:14 の点検はコードの文字列を 1 文字とみなしていたため、80 字を超える文を少なく数えていた。

| 項目 | コミット `3438653` | 手直し後 |
|---|---:|---:|
| 文数 | 116 | 120 |
| 本文の文字数 | 4805 | 4810 |
| 読点の総数（100 字当たり） | 100（2.1） | 98（2.0） |
| 80 字を超える文 | 6 | 4 |
| 1 文に読点が 4 個以上ある文 | 3 | 2 |
| 25 字以下の文が 3 文以上続く箇所 | 0 | 0 |
| 最長の文 | 110 字 | 89 字 |

書き直したのは次の 3 文である。

- ブロック図の節で、インスタンス、グルー論理、接続の 3 つを 1 文に並べていた文（110 字、読点 8 個）を箇条書きにした。
- 対象と環境の節の「…を加えたもの。」という体言止めを、「…を加えた。」に直した。
- 再現手順の冒頭で、括弧の中に入れていた失敗の理由を独立した文にした。

残した 4 文は、識別子（リポジトリ名、ブランチ名、パラメータ名）のために長くなった 1 論点の文である。読点が 4 個以上の 2 文は、道具名と追加したテストの並列なので残した。手直しは文体だけで、事実は変えていない。

### 16:22 日本語文書ルールの評価記録に追記（確認済み）

依頼には「このフィードバックがあれば記録を残してください」とある。これに従い、japanese_writing_rules/ の evaluation_report.md に「実文書への適用（2026-12-23）」の節を設け、変更記録の表に 1 行を加えた。記録した内容は次のとおりである。

- 渡す前の照合で直した事実の誤り（16:10 の節の内容）と、確認済みの事項と推定が 1 つのセルに混ざっていたこと
- 16:19 の計測値と、書き直した文の変更前後
- 気付いた点 3 つ。識別子が文長と読点数を押し上げること、計測方法で数が変わること、R5 で文を含むリスト項目と表のセルの扱いに迷ったこと
- 判断。ルールは v1.1 のまま変えず、R5 の補足候補は依頼者の感想を得るまで保留する

依頼者の感想は、この時点では受け取っていない。japanese_writing_rules/ は親とは別の Git リポジトリで、依頼者の管理下にある。追記はコミットせずに残した。

### 16:46 Ethernet UDP の試行を `rtl_lite_sim` 配下に移した

`rtl_lite_sim` を単体で管理する方針に合わせ、Ethernet UDP の試行を `rtl_lite_sim/external_cases/ethernet_udp` に移した。試行で使う本体とテストも移動先にそろえ、既存の `--events-json` と複数 RTL 入力の分類は残した。外部 RTL の既存クローンは移していない。

タイミングチャートは試行フォルダ内の WaveDrom を参照するようにした。管理外の `work/` と VCD は移動先に残した。PicoRV32 の試行の移動は許可されなかったため、Git 管理版は元のワークスペース側に残した。

Git 管理対象だけを一時フォルダに取り出し、親側の `src` と PicoRV32 の試行がない状態で検証した。テスト 15 ファイルがすべて通り、テストベンチとシナリオ再生の波形が 7 件とも一致した。ブロック図 5 枚と WaveJSON 6 点は保存済みのファイルと一致した。Edge でも、同梱の WaveDrom で 6 図が描画された。

README と報告書の更新は許可されなかったため、旧配置の記述が残っている。元のワークスペースのテストを使う PicoRV32 の回帰比較も、実行が許可されなかったため再検証していない。

### 17:06 Ethernet UDP の配置を `rtl_lite_sim` 配下に戻した

依頼者の指定に従い、ステージされていた配置変更だけを戻した。Ethernet UDP の管理対象は `rtl_lite_sim/external_cases/ethernet_udp` に戻し、単体版の本体とテストを復元した。配置と関係のない 2 ファイルのステージ済み変更はそのまま残した。

旧配置に残っていたローカル出力は削除せず、試行フォルダの管理外の `work/previous-root` へ移した。親と単体版の README から試行報告へのリンクを更新した。再現手順は、単体版の隣の `third_party` に外部 RTL を置く形に直した。

### 17:13 修正後の再現手順を一時環境で確認した

`rtl_lite_sim` の Git 管理ファイルだけを展開し、新しい仮想環境に本体をインストールした。外部 RTL は既存のローカルクローンから隣の `third_party` に取得し、`add9465` を使った。外部 RTL のパスを環境変数で上書きせず、再現手順のコマンドを実行した。

検証用スクリプトの初回は、報告書の字下げ付きのコードブロックを拾えなかった。次の実行では、Windows の短いパス名と長いパス名を文字列として比べたため、読み込み元の確認に失敗した。コードブロックの読み取りとパスの確認方法を直して再実行した。

テスト 15 ファイルがすべて通り、テストベンチの VCD 7 件を再生成した。ブロック図 5 枚と WaveJSON 6 点は、保存済みの結果と一致した。`udp_receive` 単体の CLI からも VCD を出力でき、WaveJSON の波形は保存済みの図と一致した。PicoRV32 の試行は移動せず、今回の検証には使わなかった。

### 17:27 までに PicoRV32 の試行を `rtl_lite_sim` 配下に移した

PicoRV32 の Git 管理対象 81 ファイルを `rtl_lite_sim/external_cases/picorv32` に移した。試行データを使うテストも単体版へ移し、移動先にあった生成物は上書きしなかった。README とガイドの参照先、試行スクリプトと回帰スクリプトの既定パスを更新した。

最初の波形比較では、Ethernet UDP の共通処理を読み込むと、旧版で実行するはずの処理も現行版を使っていた。共通処理で Python のモジュール検索パスを書き換えるのをやめた。現行版が必要なスクリプトだけで、その読み込み先を指定した。過去の WaveDrom テストは、クロックエッジ直前の値を記録した WaveJSON を生成してから実行した。

### 17:27 移動後の試行を検証した

- テストは親側 15 ファイル、単体版 16 ファイルがすべて通った。
- PicoRV32 の回帰テストは 38 件が通り、ブロック図 3 枚は保存済みの SVG とバイト単位で一致した。旧版と現行版の波形比較も R2 の記録と一致した。
- 作図試行では経路 A で CLI の図 3 枚を再現した。任意の経路 B（`pyslang`）は実行していない。
- 親側の `waveform_viewer` を使って過去の HTML 報告を 3 件再生成し、WaveDrom テスト 6 件が通った。
- Ethernet UDP のシナリオ 7 件を再生し、CLI とテストベンチの VCD が一致した。

移行中に、ビューアとシミュレータのソースをまとめて検索する操作は許可されなかった。その検索を使わずに検証を終えた。PicoRV32 の文書リンク 20 件は移動先を参照することを確認した。親側の README に以前から残っていた Ethernet UDP の旧リンク 2 件は、更新が許可されなかったため残した。

### 17:30 ルート直下の `external_cases` を削除した

旧フォルダに Git 管理対象もファイルもないことを確認した。OneDrive の読み取り専用属性が付いていたため、空と確認したフォルダだけ属性を解除し、下の階層から 1 つずつ削除した。ルート直下の `external_cases` がなくなったことを確認した。

### 17:45〜17:49 R3 の図と波形から仕様を 1 枚にまとめた

最終試行のブロック図と波形をもとに [SPEC.html](SPEC.html) を作った。主データ経路、フレーム形式、送受信信号を載せ、確認した動作と既知の不具合を分けて記載した。

フレーム長と受信データ数を R3 の結果に照合した。Edge での再印刷が一度タイムアウトしたため、起動オプションとログの出力先を変えて実行した。17:49 に A4 縦 1 ページに収まることと、資料へのリンク 5 件が有効であることを確認した。

### 17:53 仕様書をコミットして push した

仕様書と作業記録を `5880fa5` としてコミットし、新しいブランチ `rtl-lite-sim-standalone` に push した。`main` は変更しなかった。

### 18:00 ごろ GitHub で `src/rtlsim` が 2 つ見える原因を調べた

Git のルートは `rtl_lite_sim` ではなく、その親のワークスペースだった。このため、GitHub の最上位は親のワークスペースに対応する。親の `src/rtlsim` と単体版の `rtl_lite_sim/src/rtlsim` が、別々のフォルダとして見えていた。親の `pyproject.toml` と README は、親の `src` をパッケージとして扱っていた。

親にだけあった C4/C5 のテストを単体版のテストに統合した。親の `pyproject.toml` と README の変更は許可されなかったため、この時点では統合を保留した。

### 18:13〜18:16 外部の操作で試行データが親へ移された

作業者が操作していない時間帯に、`rtl_lite_sim/external_cases` の 150 ファイルを親の `external_cases` へ移す変更がステージされた。同時に、単体版の README が、親の `src` を案内する 7 行に置き換えられた。操作元は特定できていない。コミット済みの内容は変わっていなかった。

### 18:20〜18:39 単体リポジトリとして切り出す準備をした

依頼者の指示で、次の方針に決めた。

1. 親への移動を戻す。
2. `rtl-lite-sim-standalone` を `main` に反映する。
3. `waveform_viewer` を含めて `rtl_lite_sim` だけの履歴を切り出し、`main` に強制 push する。

親への移動を `git mv` で戻し、コミット済みの配置と差分がないことを確認した。README はコミット済みの内容から復元した。`main` は `080abfb` から `5880fa5` へ早送りで更新した。

次のファイルを親から単体版に移した。

- `waveform_viewer`（18 ファイル）
- サンプル波形 `waveform.txt`
- 開発経緯 `internal_development_history.md`
- classify の開発方針（270 行）

単体版にあった classify の進捗表（64 行）は `classify_status.md` に名前を変え、開発方針と両方残した。設計書と使用者向けガイドは、単体版の中のリンクに直した。ビューアの PNG 出力に使う Pillow を、単体版の `pyproject.toml` に追加の依存として加えた。PicoRV32 の試行スクリプト 2 本は、ビューアを単体版から読み込むように直した。

単体版のテスト 16 ファイルとビューアのテスト 21 件がすべて通った。文書のリンクは、管理外の `work/` と隣の `third_party` を指すもの以外、すべて単体版の中で解決した。

`waveform.vcd` を含めたコミットは、VCD をコミットしない条件に反するため許可されなかった。`waveform.vcd` は親に残した。ビューアのテスト 3 ファイルは、この VCD を読む代わりに、テストの中でカウンタの例から VCD を生成するように直した。生成した VCD は元のサンプルとバイト単位で一致し、ビューアのテスト 21 件が通った。最初の実行では GUI のテストが VCD を開けず、エラーのダイアログで止まった。

### 18:40〜18:51 `rtl_lite_sim` を切り出して `main` に強制 push した

準備した変更を `3fd84ad` としてコミットした。VCD はコミットに含めていない。`git subtree split --prefix=rtl_lite_sim` で `rtl_lite_sim` だけの履歴を切り出した。切り出した履歴は 6 コミットで、最上位のツリーは `3fd84ad` の `rtl_lite_sim` と一致した。

切り出した内容を一時フォルダに展開し、親のファイルがない状態で検証した。テスト 16 ファイルとビューアのテスト 21 件がすべて通った。

`main` が `5880fa5` のままであることを条件に、`7b87204` で強制 push した。GitHub の `main` では、最上位に `src`、`waveform_viewer`、`external_cases` がそれぞれ 1 つだけあることを確認した。`external_cases` の下には `ethernet_udp` と `picorv32` がある。

切り出し前の履歴をバックアップ用ブランチとして公開する操作は、許可されなかった。代わりに `rtl-lite-sim-standalone` を削除せずに残し、`5880fa5` までの履歴のバックアップとした。`3fd84ad` は手元のリポジトリにだけある。検証用の一時作業ツリーは削除した。`.git` に残った作業ツリーの管理情報は、削除が許可されなかったため残した。
