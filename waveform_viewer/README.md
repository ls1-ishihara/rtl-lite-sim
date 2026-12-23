# Waveform Viewer (波形ビューワ GUI ツール)

Python 標準の Tkinter を用いた、軽量で依存関係なしに動作するデジタル回路波形ビューワ GUI アプリケーションです。  
Verilog/SystemVerilog シミュレーションで出力される **VCD (Value Change Dump)** 形式 (`*.vcd`)、および **テキスト表形式 (ASCII波形)** (`*.txt`) の両方に対応しています。

GUIは標準ライブラリで動作します。追加のPNG出力機能のみPillowを使用し、GUIを開かずに信号・時刻範囲・画像サイズを指定できます。

---

## 主な機能

1. **複数フォーマット対応**
   - **VCD 形式 (`.vcd`)**: `$timescale`, `$var`, `$dumpvars`, 各時刻の値変化（1ビット信号、マルチビットバス信号）を完全解析。
   - **テキスト表形式 (`.txt`)**: `rtl_lite_sim` の ASCII 波形テーブル (`cycle | 0 1 2 ...`) や空白区切り波形ログを自動認識。
   - 拡張子およびファイル内容からの**フォーマット自動判別**。

2. **波形描画 & 可視化**
   - **1ビット信号**: High (1), Low (0), 不定値 (X), 高インピーダンス (Z) の矩形波・エッジ描画。
   - **マルチビット信号 (Bus)**: バス（六角形/長方形）形状での値表示。
   - **基数 (Radix) 表示切替**: 16進数 (Hex)、10進数 (Dec)、2進数 (Bin)、8進数 (Oct)、生データ (Raw) のリアルタイム切り替え。
   - **信号ごとの基数個別設定**: 信号名を右クリックして特定の信号のみ 10進数 / 16進数等に個別変更可能。

3. **操作性・インタラクション**
   - **タイムカーソル**: キャンバス上をクリックまたはドラッグしてカーソルを移動。カーソル位置での各信号の値を左側パネルにリアルタイム表示。
   - **エッジナビゲーション**: `[` (前エッジ) / `]` (次エッジ) ボタン・キーで、信号の値変化点へ素早くジャンプ。
   - **ズーム機能**: ズームイン (`Ctrl + +`), ズームアウト (`Ctrl + -`), 100% 表示 (`Ctrl + 0`), 全体表示 (`Ctrl + F`), `Ctrl + マウスホイール`。
   - **スクロール同期**: 左側信号パネルと右側波形キャンバスの縦スクロール同期、タイムルーラーと波形キャンバスの横スクロール同期。
   - **信号名検索 & フィルタ**: ツールバー右側の検索ボックスから信号名をインクリメンタルフィルタリング。
   - **信号順序並べ替え**: 信号名を右クリックして上/下へ移動可能。

---

## ディレクトリ構成

```text
waveform_viewer/
├── __init__.py           # パッケージ初期化
├── __main__.py           # python -m waveform_viewer 実行用
├── app.py                # メイン GUI アプリケーション
├── canvas.py             # 波形描画キャンバス・タイムルーラー・カーソル制御
├── png_export.py         # GUIを開かないPNGタイミングチャート出力
├── requirements.txt      # PNG出力用のPillow依存
├── run.py                # 直接起動用スクリプト
├── README.md             # ドキュメント
├── parser/               # 波形パーサーモジュール
│   ├── __init__.py
│   ├── base.py           # WaveformData, Signal などのデータモデル
│   ├── vcd_parser.py     # VCD フォーマットパーサー
│   ├── txt_parser.py     # テキスト波形パーサー
│   └── loader.py         # ファイル自動判別ローダー
└── tests/                # 単体テスト
    ├── __init__.py
    ├── test_gui.py
    ├── test_txt_parser.py
    └── test_vcd_parser.py
```

---

## 起動方法

Python 環境（3.8以上）があれば、追加の外部ライブラリをインストールすることなくそのまま実行できます。

### 1. ファイルを指定して起動

```bash
# VCD ファイルを開く場合 (rtl_lite_sim ディレクトリ直下で実行)
python -m waveform_viewer waveform.vcd

# テキスト波形ファイルを開く場合
python -m waveform_viewer waveform.txt
```

または `run.py` からも起動できます:

```bash
python waveform_viewer/run.py waveform.vcd
```

### 2. ファイル指定なしで起動（GUI上でファイル選択）

```bash
python -m waveform_viewer
```

起動後、ツールバーの「📁 開く」ボタンまたはメニューの `ファイル -> ファイルを開く...` (Ctrl+O) から任意の波形ファイルを選択できます。

### 3. GUIを開かずにPNGを保存する

以下は`rtl_lite_sim`ディレクトリから実行するPowerShellコマンドです。PNG出力用の依存を最初に導入します（GUIのみ利用する場合は不要）。

```powershell
.\.venv\Scripts\python.exe -m pip install -r .\waveform_viewer\requirements.txt
```

プロジェクトの依存管理には`waveform-export` optional extraも定義しています。ビューアは従来どおりソースディレクトリから起動します。

信号名と波形の時刻範囲を確認します。このコマンドはPillow不要で、ウィンドウを開きません。

```powershell
.\.venv\Scripts\python.exe -m waveform_viewer ..\generate_rtl\sd-card-model\sd_card_model.vcd --list-signals
```

最初のCMD17のR1終了からDAT0先頭までを、1280×520ピクセルのPNGへ出力する例:

```powershell
.\.venv\Scripts\python.exe -m waveform_viewer ..\generate_rtl\sd-card-model\sd_card_model.vcd `
  --export-png .\sd_card_data_head.png `
  --signal sd_clk `
  --signal tb_sd_card_model.dut.response_done `
  --signal tb_sd_card_model.dut.sd_cmd_oe `
  --signal tb_sd_card_model.dut.sd_dat0_oe `
  --signal sd_dat0 `
  --signal tb_sd_card_model.dut.memory_data `
  --start 13275000 --end 13585000 --width 1280 --height 520 --radix hex
```

| 引数 | 内容 |
| --- | --- |
| `--export-png PATH` | PNG保存先。親ディレクトリは事前に作成する。既存のPNGは置換する。 |
| `--signal NAME` | 表示したい信号を上から順に繰り返し指定。部分一致ではなく信号名を指定する。バス末尾の`[7:0]`等は省略可。省略して名前が重複する場合はエラー。 |
| `--start`, `--end` | 波形の整数tickで開始／終了を指定。1 psのVCDでは`13375000`が13.375 us。単位換算や範囲外への自動補正は行わない。 |
| `--width`, `--height` | PNGのピクセル数。既定1280×720。幅640以上、高さ160以上、各8192以下、総1600万ピクセル以下。 |
| `--radix` | `hex`（既定）、`dec`、`bin`、`oct`、`raw`。 |

- 信号指定なしの場合は全信号を表示し、時刻指定なしの場合は波形全体を表示します。全信号が指定高さに収まらなければ、必要な高さをエラー表示します（信号を黙って省略しません）。
- 波形に記録された範囲内で`start < end`が必要です。範囲はローダーが保持するイベントの最小／最大時刻です。変化がない定数波形で範囲が0のみの場合は、区間を決められないためエラーになります。
- 存在しない信号、重複指定、無効なサイズ、保存失敗などは標準エラーへ表示し、終了コード2を返します。成功すると保存先を表示して終了します。入力波形自身への上書きは拒否します。
- 画面キャプチャではなく直接描画するため、画面解像度やウィンドウの重なりに依存しません。GUIの操作部やカーソルは含まず、信号名・時間軸・波形を出力します。
- 同一画素に複数イベントがある場合は密集区間として灰色の縦線を表示します。エッジが消えた平坦な波形として解釈しないでください。個々のビットを見る場合は範囲を狭めるか画像幅を広げます。描画要素数は画像幅と信号数で制限しますが、VCDの読み込みメモリは元ファイルのイベント数に依存します。
- 画像内のフォントは環境に依存しないPillow標準フォントです。非Latin文字はエスケープ表記となります。PNGメタデータには元の信号名・範囲・timescale・基数を保存します。

---

## ショートカットキー一覧

| キー操作 | 機能 |
|---|---|
| `Ctrl + O` | ファイルを開く |
| `Ctrl + R` | 現在開いているファイルの再読み込み |
| `Ctrl + Q` | アプリケーション終了 |
| `Ctrl + +` / `Ctrl + ホイール上` | ズームイン |
| `Ctrl + -` / `Ctrl + ホイール下` | ズームアウト |
| `Ctrl + 0` | ズーム倍率を 100% (標準) にリセット |
| `Ctrl + F` | 波形全体が収まるように全体表示 (Zoom Fit) |
| `[` | 選択中信号の前のエッジ (変化点) へジャンプ |
| `]` | 選択中信号の次のエッジ (変化点) へジャンプ |
| `Shift + マウスホイール` | 横スクロール |
| `マウス左クリック` | 時間カーソルを移動 |
| `マウス左ドラッグ` | 選択範囲にズーム |
| `Ctrl + マウスホイール` | ポインター位置を中心にズーム |
| 信号行を選択して `Delete` | 表示から信号を除外 |
| `左ペイン信号名を右クリック` | 信号ごとの基数変更 (Hex/Dec/Bin/Oct)、信号順序変更 |

---

## テスト実行

```bash
python -m unittest discover -s waveform_viewer/tests
```
