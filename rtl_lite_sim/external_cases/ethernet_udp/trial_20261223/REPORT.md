# 試行報告: Ethernet-design-verilog を rtl_lite_sim で扱う（2026-12-23）

対象は [maxs-well/Ethernet-design-verilog](https://github.com/maxs-well/Ethernet-design-verilog)（コミット `add9465`、v1.2、GPL-2.0）のリポジトリ直下の RTL 5 ファイルである。実行の経過は [WORKLOG.md](WORKLOG.md) に時系列で記録した。

## 結論

改修後の rtl_lite_sim で、依頼の 5 項目すべてを元の RTL に対して実行できた。RTL は書き換えておらず、対象リポジトリに含まれない Quartus の IP `io_buf` だけをスタブ（8 ビットの素通し）で補った。改修前の rtl_lite_sim では 5 ファイル中 3 ファイルが読み込みか構文解析で止まり、行数を保つ書き換え（シム）を当てて初めて実行できた。

| 項目 | 結果 | 成果物 |
|---|---|---|
| 内容推定 | RTL を読み、シミュレーションで動作を確かめた。`classify` は一般的な分類しか返さない（H13） | この報告の「内容推定」 |
| ブロック図 | 5 モジュールの SVG を出力した。図中の行番号は元の RTL と一致する | [figures/](figures/) |
| 内部信号を駆動できるテストベンチ | サブモジュールをトップにし、上位では内部信号になる入力（`udp_send` の `crc`、`udp_receive` の受信データ）を Python から駆動した | [tb/](tb/)、[run_tb.py](run_tb.py)、[scenarios/](scenarios/) |
| VCD | Python のテストベンチから 7 ケースの VCD を出力した。`udp_receive` 単体は、保存したシナリオから CLI で出力できる。ループバックでは、CLI と Python のテストベンチの VCD が一致した | `work/round3/vcd/`（管理外。スクリプトで再生成する） |
| WaveDrom タイミングチャート | 本体に追加した `export_wavejson()` で 6 図の WaveJSON を作り、WaveDrom 3.8.0 で描画できることを確かめた | [wavejson/](wavejson/)、[TIMING.html](TIMING.html) |

結論の成立範囲と制約は次のとおりである。

- 期待値は Python の参照モデル（`zlib.crc32` と IPv4 ヘッダチェックサムの計算）で作った。iverilog などの別のシミュレータは環境に無く、他のシミュレータとの突き合わせはしていない。
- rtl_lite_sim のクロックは 1 系統である。この設計は `ethernet_top` で送信側と受信側に同じ `e_rxc` を与えるので、1 系統で扱える。送受信のクロックが異なる構成は試していない。
- VCD はクロックエッジ後の値だけを記録し、クロック信号を含まない（H12）。タイミングチャートは、エッジ直前の値で作ることでこの問題を避けた。

RTL には、送信フレームの FCS が全フレームで標準の値と一致しない不具合をはじめ、12 件の問題が見つかった（「RTL で見つかった問題」を参照）。

## 対象と環境

- 対象: `third_party/Ethernet-design-verilog`（コミット `add9465`）。`hdl/` の v1.0 は使っていない。ライセンスが GPL-2.0 なので、RTL 本体はこのリポジトリへ複製していない。出自は [provenance.json](provenance.json) に記録した。
- rtl_lite_sim: ブランチ `rtl-lite-sim-standalone` の HEAD `080abfb` にあるルートの `src/rtlsim` を使い、この試行の改修（R2）を加えた。
- 実行環境: Python 3.14.6、lark 1.3.1、Windows 11。iverilog、Verilator、Yosys、GTKWave、Node.js は入っていない。

試行は 3 段階で進めた。

1. R1: 改修前の rtl_lite_sim で元の RTL を実行し、止まった箇所をシムで 1 つずつ回避して問題を洗い出した。
2. R2: 本体（`src/rtlsim`）を改修し、既存テストと PicoRV32 の既存成果で回帰がないことを確かめた。
3. R3: 改修後の本体で、シムを使わずに R1 と同じスクリプトを再実行した。

## 内容推定

RTL を読んで推定し、テストベンチで動作を確かめた。「確認済み」はシミュレーションで確かめたこと、「推定」は RTL を読んだだけのことを指す。

| モジュール | 役割 | 根拠 |
|---|---|---|
| `ethernet_top` | ボード用のトップ。送信の設定を固定値でつなぐ（データ `0x66` を 1000 バイト、宛先 MAC `30:5a:3a:ea:65:38`、宛先 IP `192.168.0.3`、ポート 8080、`DF=1`）。`cvt_tx=1` に固定しているので、送信を繰り返し続ける。受信側の出力はどこにもつながない | 確認済み。1054 バイトのフレームを 16 サイクル間隔で送り続けた |
| `ethernet` | 送信（`udp_send`）、CRC（`crc`）、出力バッファ（`io_buf`）、受信（`udp_receive`）をまとめるラッパー。送信クロック `e_gtxc` は `e_rxc` をそのまま出す。パラメータで送信元と受信側の MAC、IP、ポートを決め、`UDP_SEND_OPEN` と `UDP_RECEIVE_OPEN` で送受信を切り替える | 確認済み（送信を受信へ直結するループバックで 16 バイトを受信した） |
| `udp_send` | UDP/IPv4/Ethernet のフレームを 1 バイトずつ送る。状態は `IDLE`→`SEND_PRE`→`SEND_MAC`→`SEND_HEADER`→`SEND_DATA`→`SEND_CRC`→`IDLE_CODE` と進み、`start` が 1 のままなら `T_AGAIN`→`MAKE_IP`→`IDLE` を経て次のフレームに移る。プリアンブルの送信中にヘッダを組み立て、IP ヘッダチェックサムを 5 サイクルで計算する。UDP チェックサムは 0 にする。送るデータは `tx_dv` で上位に 1 バイトずつ要求する | 確認済み。フレーム長は 8 + 14 + 20 + 8 + データ長 + 4 バイトだった |
| `udp_receive` | 受信したフレームからヘッダを取り出し、宛先 MAC（またはブロードキャスト）、宛先 IP、宛先ポート、プロトコル番号 0x11 が一致したときだけ、データを `update` と `data_o` で 1 バイトずつ出す（ただし不一致でも最初の 1 バイトで `update` が立つ。「RTL で見つかった問題」の No.6）。状態は `IDLE`→`R_PRE`→`R_MAC`→`R_HEADER`→`R_DATA`→`R_FIHISH` と進む | 確認済み（6 ケース）。SFD と FCS を検査しないことも確かめた。IP ヘッダチェックサムと EtherType を調べないことは推定である（RTL に該当する処理が無い） |
| `crc` | Ethernet の CRC-32 を 1 サイクルに 1 バイトずつ計算する。入力のビット順を反転して使い、現在値 `Crc` と次の値 `CrcNext` を出す | 確認済み。乱数 64 バイトで、全サイクルの CRC レジスタが参照モデルと一致し、FCS は zlib と同じ `a1 a2 05 30` になった |

`classify` の分類とスコアは次のとおりだった。`classify` は一般的な分類と名前に基づく推定しか返さないため、Ethernet や UDP の機能は分からない。内容推定には補助として使った。

- `crc`: control（0.58）
- `udp_send`: datapath（0.85）
- `udp_receive`: control（0.80）
- `ethernet`: datapath（0.40）
- `ethernet_top`: datapath（0.15）

## ブロック図

`run_flow.py` で 5 モジュールの図を出力した（[figures/](figures/)）。`ethernet` の図からは、次の 3 つが読める。

- 4 つのインスタンス（`io_inst`、`udp_s_inst`、`crc_inst`、`udp_r_inst`）
- グルー論理（`e_gtxc`、`e_mdio`、`e_reset` の `assign`）
- 13 本の接続

`crc_inst` が `io_inst` の出力（`e_txd`）を入力に取ることも図から分かる。

R3 で元の RTL から作った図は、R1 で行数を保つシムから作った図とバイト単位で一致した。図中の行番号（`udp_r_inst` は `ethernet.v:184`）は元の RTL と一致する。

この図には 2 つの制約がある。ポートはすべて「その他ポート」に分類され、送信、受信、PHY 設定といった機能ごとの区分は出ない（H13）。クロック `clk` は全ブロックに分配されるため図から省かれる。

## 内部信号を駆動できるテストベンチ

依頼者と決めた方針に従い、上位では内部信号になるポートを持つモジュールをトップにして、Python のテストベンチから直接駆動した。rtl_lite_sim に force や deposit の機能は追加していない。

- `udp_send` をトップにし、`crc_inst` の出力にあたる入力 `crc` を、Python の CRC モデルで毎サイクル駆動した。`crc` を 0 に固定する故障注入もした。
- `udp_receive` をトップにし、受信データ `rxd` と `e_rxdv` を駆動した。与えたフレームには、宛先ポート不一致のもの、SFD と FCS を壊したもの、FCS に 0x55 を含むものなどがある。
- `ethernet` をトップにし、送信出力 `e_txd` と `e_txen` を同じサイクルで受信入力 `e_rxd` と `e_rxdv` へ戻すループバックを作った。

R3 の主な結果は次のとおりである。結果は [results/round3/](results/round3/) に残した。

| テスト | 結果 |
|---|---|
| ループバック（宛先 MAC `000a3501fec0`） | 70 バイトを送り、16 バイトを受信した。受信データは送信データと一致した。送信フレームで期待と違うのは FCS だけだった |
| ループバック（宛先 MAC `00003501fec0`） | 受信しなかった。受信側の MAC `000a3501fec0` と上位 16 ビットが違うので、正しい動作である。R1 では H9 で受信側の MAC が下位 32 ビットに切れていたため、この宛先で受信できた |
| `udp_send` 単体（CRC モデルで駆動） | ループバックと同じ 70 バイトを送った |
| `udp_send` 単体（`crc` を 0 に固定） | FCS が `ff ff ff ff` になった |
| `udp_send` 単体（桁上がりあり） | 宛先 IP `c0a8796f` で IP チェックサムが `ffff` になった。正しくは `fffe` である |
| `crc` 単体（乱数 64 バイト） | 参照モデルと一致した |
| `udp_receive` 単体（6 ケース） | 通常とブロードキャストは 16 バイトを受信し、宛先 MAC 不一致は受信しなかった。宛先ポート不一致でも `update` が 1 周期立った。SFD と FCS が壊れたフレームも受信した。FCS に 0x55 を含むフレームの直後のフレームを失った |
| `ethernet_top`（2300 サイクル） | 1054 バイトのフレームを 2 回送り切り、3 回目の送信を始めた。フレーム間は 16 サイクルで、`busy` はフレームの切れ目ごとに 1 周期だけ 1 になった |

Python のテストベンチの入力履歴は、7 本のシナリオ JSON として [scenarios/](scenarios/) に保存した。同じフォルダの `smoke_reset.json` は、R1 で CLI を確かめるために作ったものである。7 本を `run_scenario_file` で再生すると、エッジ後の波形とエッジ直前の波形がすべて Python のテストベンチと一致し、シナリオのチェックもすべて通った。

## VCD

`run_tb.py` は 7 ケースの VCD を `work/round3/vcd/` に出力する。`udp_receive` 単体のケースは、保存したシナリオから CLI で出力できる（「再現手順」を参照）。ループバックのシナリオを CLI の `run --vcd` で再生した VCD は、Python のテストベンチが出力した VCD と一致した。VCD は .gitignore のとおり管理外とし、スクリプトで再生成する。

## WaveDrom タイミングチャート

R2 で本体に追加した `Simulator.export_wavejson()` で、6 図の WaveJSON を作った（[wavejson/](wavejson/)）。列 n には「エッジ n の後、エッジ n+1 の前の値」を置く。こうすると、エッジ n+1 で取り込まれる入力と、エッジ n で更新されたレジスタが同じ列に並び、1 サイクルの遅れが図で読める。R1 で試行側に書いた変換（`tb/tbkit.py` の `wavejson_periods`）の出力と比べ、6 図とも一致した。

| 図 | 内容 |
|---|---|
| `eth_tx_start` | 送信開始。`SEND_PRE` でプリアンブルと SFD を送り、`SEND_MAC` で宛先 MAC を送る |
| `eth_tx_data_fcs` | データの送信と CRC の更新 |
| `eth_rx_data` | 受信データが `update_rx` とともに出る様子 |
| `rx_wrong_port_pulse` | 宛先ポート不一致でも `update` が 1 周期立つ様子 |
| `rx_fcs55_loss` | FCS 中の 0x55 で `R_PRE` に入り、次のフレームを失う様子 |
| `top_again_busy` | 連続送信の切れ目（`IDLE_CODE`→`T_AGAIN`→`MAKE_IP`→`IDLE`）と `busy` |

[TIMING.html](TIMING.html) は、試行フォルダに同梱した WaveDrom 3.8.0 で 6 図を描く。Edge のヘッドレスモードで開き、6 図すべてが描画されることを DOM で確かめた。図の幅は最大 3220 ピクセルあり、ブラウザでは横にスクロールして読む。

## rtl_lite_sim の問題と解消方針

ID は WORKLOG.md と共通である。

| ID | 問題 | 状態 | 対応または解消方針 |
|---|---|---|---|
| H1 | `always @(posedge clk or negedge rst_n)` のような複数エッジの感度リスト（非同期リセット）を受け付けない | R2 で解消 | 本体先頭の `if` 条件で参照する信号をリセット、残る 1 つをクロックとみなす。リセットが有効な間は、評価のたびにリセット側の代入を反映する |
| H2 | `always @ (*)` を受け付けない | R2 で解消 | `always @*` と同じに扱う |
| H3 | 非 ANSI のポート宣言を受け付けない | R2 で解消 | 本体のポート宣言の向きと幅をポートリストへ反映する |
| H4 | `localparam A = 1, B = 2;` の列挙を受け付けない | R2 で解消 | 列挙、`integer` 型、範囲付きの宣言を受け付ける |
| H5 | 空文 `default: ;` を受け付けない | R2 で解消 | 空文を受け付ける |
| H6 | マクロ外の行末 `\` を受け付けない | R2 で解消 | 前処理で取り除く |
| H7 | ソースを UTF-8 だけで読むため、GB2312 のコメントで止まる | R2 で解消 | UTF-8 で読めなければ Latin-1 で読む。CLI、ランナー、構造抽出の読み込みを `source_io.py` に統一した |
| H8 | Quartus の IP `io_buf` が無い | スタブで回避 | ベンダーの IP なので本体では扱わない。[stubs/io_buf.v](stubs/io_buf.v) を使う |
| H9 | パラメータを 32 ビットに切る。48 ビットの MAC は上位 16 ビットを失い、連結の中のパラメータはビット位置がずれる | R2 で解消 | 宣言の範囲、`integer`、値の式の順で幅を決め、上書き時は上書き値の幅を使う |
| H10 | PicoRV32 を使うテストが `third_party/` をリポジトリの親フォルダから探すため、リポジトリ直下に置くと何もせずに成功扱いになる | 試行側で回避 | [regress_rtlsim.py](regress_rtlsim.py) でテストのパス定数を差し替えて実行した。本体では、環境変数で `third_party/` の場所を指定でき、見つからないときはスキップと表示するようにテストを直すことを提案する |
| H11 | WaveDrom 形式の出力が無い | R2 で解消 | `Simulator.export_wavejson()` と CLI の `--wavejson` 系オプションを追加した。CLI には状態名とタイトルを指定するオプションがまだ無いので、追加を提案する |
| H12 | VCD はエッジ後の値だけを記録し、クロック信号を含まない。入力を設定した次のエッジで出力が変わる 1 サイクルの遅れが、VCD では見えない | 提案のみ | VCD に半周期ごとの時刻を割り当ててクロックを出力し、エッジ直前の値も記録する方式を提案する。波形ビューアで見たときの読みやすさに関わるので、本体の設計判断として扱う |
| H13 | `classify` とブロック図のポート分類が一般的な名前の規則に基づき、プロトコルの機能を判別しない | 提案のみ | 利用者が分類の規則（名前のパターンと分類名）を追加できるようにすることを提案する |

R2 の改修では既存の 12 ファイル（本体 8、テスト 3、README）を変更し、545 行を追加して 39 行を削除した。読み込みの処理をまとめた `source_io.py`（18 行）は新しく加えた。回帰の確認結果は次のとおりである。

- `tests/` の 16 ファイルはすべて成功した。追加したテストでは、H1〜H7 と H9 の構文と幅、非同期リセット、`export_wavejson()`、CLI の `--wavejson` を確かめる。
- `regress_rtlsim.py` で PicoRV32 系のテストを実際に実行し、改修前は 33 件、改修後は 38 件がすべて成功した。PicoRV32 のブロック図 3 枚は、改修前後とも保存済みの図とバイト単位で一致した。
- PicoRV32 のシナリオ 2 本の波形を改修前後で比べると、値が変わったのは `TRACE_BRANCH`、`TRACE_ADDR`、`TRACE_IRQ` の 3 つのパラメータだけだった。改修前は 36 ビットの値が 32 ビットに切られて 0 になっていた。PicoRV32 でも H9 が起きていたことになる。

H1 の非同期リセットには制約が残る。シミュレータのクロックは 1 系統で、`tick()` はクロック名とエッジの向きを見ない。リセットは `set()` だけでは反映されず、`eval()`、`tick()`、`load()` の中の評価で反映される。

`docs/` の設計書と利用者ガイドは、権限の確認で `docs/` の検索が拒否されたため更新していない。変更点はルートの README.md に書いた。`docs/` への反映は別の作業として残る。

## RTL で見つかった問題

rtl_lite_sim のシミュレーションと RTL の読み取りの両方で確かめたものを「確認済み」、RTL を読んだだけのものを「推定」とした。修正案はいずれも試していない。

| No. | 箇所 | 現象 | 確認 | 修正案 |
|---|---|---|---|---|
| 1 | `udp_send.v:238〜243`、`ethernet.v:163〜171` | 送信フレームの FCS が、最後のデータバイトを除いて計算される。`crc` は `io_buf` の出力 `e_txd` を 1 サイクル遅れで取り込むが、`crcen` は最後のデータバイトを送る前に 0 になる | 確認済み（全フレーム） | 最後のデータバイトまで `crcen` を 1 にし、FCS の 1 バイト目は更新後の CRC（`CrcNext` など）から作る |
| 2 | `udp_send.v:336` | FCS の 4 バイト目で、CRC のビット 2 の代わりにビット 1 を使う（`crc[1], crc[1]`） | 確認済み（CRC のビット 1 と 2 が異なるフレームで一致しない） | `crc[2]` に直す |
| 3 | `udp_send.v:418〜422` | IP ヘッダチェックサムの桁上がりを 1 回しか折り返さないため、折り返しで再び桁上がりが出ると 1 ずれる | 確認済み（宛先 IP `c0a8796f` で `ffff`、正しくは `fffe`） | 折り返しを 2 回にする |
| 4 | `udp_receive.v:96〜97` | `rx_total_len` が宛先 IP の上位 16 ビット（`ip_header[31:16]`）を、`rx_data_len` が宛先ポート（`udp_header[47:32]`）を出す | 確認済み（`c0a8` と `1f40`） | IP の全長 `ip_header[143:128]` と UDP の長さ `udp_header[31:16]` を出す |
| 5 | `udp_receive.v:98〜99` | `DF` と `MF` が送信元 IP のビット 1 と 2 を出す | 確認済み（ループバックの `DF_rx=1` は送信元 IP `c0a80002` のビット 1 と一致した） | `ip_header[110]` と `ip_header[109]` を出す |
| 6 | `udp_receive.v:127`、`udp_receive.v:284〜303` | 宛先 IP、宛先ポート、プロトコルの判定が `R_DATA` に入ってから行われるため、不一致でも最初のデータバイトで `update` が 1 周期立つ | 確認済み | `R_HEADER` の最後で判定し、不一致なら `R_DATA` に入らない |
| 7 | `udp_receive.v` 全体 | SFD を確かめず、FCS も検査しないので、壊れたフレームを受信する。IP ヘッダチェックサムと EtherType も調べない | SFD と FCS は確認済み。IP ヘッダチェックサムと EtherType は推定 | 受信側に CRC を置いて FCS を検査し、不一致のフレームを知らせる信号を加える |
| 8 | `udp_receive.v:157〜158`、`udp_receive.v:180` | `R_FIHISH` から `IDLE` に戻った後も FCS の受信が続き、FCS に 0x55 があるとプリアンブルとみなして `R_PRE` に入る。この結果、次のフレームを失う | 確認済み（FCS `52 51 a2 55`） | `e_rxdv` が 0 になるのを待ってから次のプリアンブルを受け付ける |
| 9 | `udp_receive.v:79`、`ethernet.v:69` | `rxer` はどこからも代入されず、入力 `e_rxer` はどこにもつながっていない。受信エラーは無視される | 推定 | `e_rxer` を `udp_receive` へつなぎ、`rxer` に取り込む |
| 10 | `ethernet.v` | 出力 `e_mdc` はどこからも駆動されない。`UDP_SEND_OPEN != 1` では `e_gtxc` が 2 か所から駆動される | 推定 | `e_mdc` を固定値で駆動し、`e_gtxc` の先頭の `assign` を generate の分岐の中へ移す |
| 11 | `udp_receive.v:73` | 状態名 `R_FIHISH` は FINISH の誤記と考えられる。動作には影響しない | 推定 | 名前を直す |
| 12 | `udp_receive.v:46`、`udp_receive.v:48` | 出力 `src_mac` が 49 ビット、`src_port` が 17 ビットで宣言されている。最上位ビットは常に 0 で、`ethernet` の 48 ビットと 16 ビットのポート（`ethernet.v:98`、`ethernet.v:100`）へつなぐときに捨てられるので、動作には影響しない | 推定 | `[47:0]` と `[15:0]` に直す |

## 試行中に直した自作スクリプトの不具合

rtl_lite_sim や対象の RTL ではなく、試行のために書いたスクリプトの不具合である。いずれも直してから再実行した。

- シムの正規表現 `^\s*` が前の行の改行まで含めて一致し、行数がずれた。
- シムが CRLF の行の行末 `\` を検出できなかった。
- シムの書き出しで CRLF が `\r\r\n` になり、図中の行番号がほぼ 2 倍になった。
- IP チェックサムの桁上がりを起こす宛先 IP を探す処理が、矛盾する 2 つの条件を同時に満たそうとしていた。
- `ethernet_top` の最初のバイトを取りこぼしていた。
- 1 周期しかない状態名や 32 ビットの値がタイミングチャートで重なった。横幅の倍率 `hscale` を加えて直した。
- `regress_rtlsim.py` の初回実行で、改修前の側の入力フォルダが見つからず 9 件が失敗した。
- Edge のスクリーンショットを `Start-Process` で撮ると、空白を含む保存先のパスが分かれて失敗した。
- WORKLOG.md の R1 の節を PowerShell のパイプ経由で書いたため文字化けした。削除は権限の確認で拒否されたので、文字化けした節を残し、その下に書き直した。

## 権限の確認で拒否された操作

次の操作は拒否されたため、再試行せずに別の方法を取るか、残作業とした。

- WORKLOG.md の文字化けした節の削除: 節を残し、注記と書き直しを加えた。
- Edge の `--allow-file-access-from-files`: 付けずに描画を確かめた。
- `docs/` とリポジトリ全体の検索: `docs/` は更新していない。
- `third_party/picorv32/picorv32.v` の検索: パラメータの幅はシミュレータの `signal_info()` で確かめた。
- `work/` の一時ファイルの削除: `work/` は管理外なので残した。
- リポジトリの親フォルダの参照: H10 の確認は、テストのパス定数を読むことで代えた。

## 再現手順

親ワークスペースでは `rtl_lite_sim` フォルダから実行する。単体でクローンした場合は、そのクローンのルートから実行する。[README.md](../../../README.md#セットアップ) に従って `.venv` を作り、本体をインストールする。

1. `rtl_lite_sim` と同じ階層の `third_party` に対象をクローンする。同じ場所に既存のクローンがあれば、クローンのコマンドは省く。

   ```powershell
   $rtl = "..\third_party\Ethernet-design-verilog"
   git clone https://github.com/maxs-well/Ethernet-design-verilog.git $rtl
   git -C $rtl checkout add9465
   ```

2. 本体のテストを実行する。`PYTHONIOENCODING` に `utf-8` を設定すると、Windows の CLI テストで文字コードが合わなくなるため、テスト時は設定を外す。

   ```powershell
   Remove-Item Env:\PYTHONIOENCODING -ErrorAction SilentlyContinue
   foreach ($t in Get-ChildItem tests\test_*.py) {
       .\.venv\Scripts\python.exe $t.FullName
       if ($LASTEXITCODE -ne 0) { throw "Test failed: $($t.Name)" }
   }
   ```

3. プロジェクトのルートからテストベンチを実行する。続けて分類、ブロック図、タイミングチャートを生成する。

   ```powershell
   $trial = "external_cases\ethernet_udp\trial_20261223"
   .\.venv\Scripts\python.exe "$trial\run_tb.py" --round 3
   .\.venv\Scripts\python.exe "$trial\run_flow.py" --round 3
   .\.venv\Scripts\python.exe "$trial\make_timing_html.py" --round 3
   ```

4. `udp_receive` 単体の VCD と WaveJSON を、同じ場所で CLI から出力する。出力先は手順 3 で作られる。

   ```powershell
   $out = "$trial\work\round3\cli"
   .\.venv\Scripts\python.exe -m rtlsim run "$rtl\udp_receive.v" "$trial\scenarios\udp_receive_wrong_port.json" `
       --top udp_receive --vcd "$out\udp_receive_wrong_port.vcd" `
       --wavejson "$out\udp_receive_wrong_port.wave.json" `
       --wavejson-signals "e_rxdv,rxd,state,cnt,update,data_o" --wavejson-start 52 --wavejson-end 60 --wavejson-hscale 3
   ```

過去の PicoRV32 の結果と比較する場合は、`..\third_party\picorv32` に外部 RTL を用意する。回帰スクリプトは、単体版にあるテストと [PicoRV32 の試行データ](../../picorv32/) を使う。詳細は [regress_rtlsim.py](regress_rtlsim.py) に記載した。Ethernet UDP の再現には不要である。

R1 の結果（[results/round1/](results/round1/)）は、移動前のワークスペースにあった改修前の本体（`080abfb`）で作った。改修後の本体で `run_round1.py` や `--round 1` を実行すると、H9 などが解消された結果になり、R1 の結果とは一致しない。保存済みの結果と作業記録のパスは当時の配置を示す。

## ファイル一覧

| パス | 内容 |
|---|---|
| [WORKLOG.md](WORKLOG.md) | 時系列の作業記録 |
| [provenance.py](provenance.py)、[provenance.json](provenance.json) | 対象の出自（URL、コミット、SHA-256、実行環境） |
| [common.py](common.py) | 試行スクリプト共通のパス解決と、結果 JSON からローカルの絶対パスを除く処理 |
| [run_round1.py](run_round1.py)、[shim/make_shim.py](shim/make_shim.py) | R1 のそのままの実行と、行数を保つシム |
| [stubs/io_buf.v](stubs/io_buf.v) | `io_buf` のスタブ |
| [tb/](tb/) | テストベンチ（参照モデル `ethref.py`、補助 `tbkit.py`、各ケース `cases.py`） |
| [run_tb.py](run_tb.py) | テストベンチの実行、シナリオの再生、VCD と WaveJSON の出力 |
| [run_flow.py](run_flow.py) | `classify` と `diagram` の実行 |
| [make_timing_html.py](make_timing_html.py) | WaveJSON の検査と TIMING.html の出力 |
| [regress_rtlsim.py](regress_rtlsim.py)、[compare_picorv32_waveforms.py](compare_picorv32_waveforms.py) | R2 の回帰確認 |
| [scenarios/](scenarios/)、[wavejson/](wavejson/)、[figures/](figures/)、[TIMING.html](TIMING.html) | R3 の成果物 |
| [results/](results/) | 各段階の結果 JSON |
