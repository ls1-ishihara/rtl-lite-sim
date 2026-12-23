# classify機能ロードマップ（standalone版）

## 状態

- C1 静的feature extractor: 完了
- C2 rule-based classifier: 完了
- C3 CLI/API公開: 完了
- C4 シナリオテンプレート連携: 完了
- C5 波形イベント抽出: 完了

## 入力

- 単一RTLファイル、または複数RTLファイル
- 任意の`--top`指定
- 実行後のpost-edge/pre-edge波形

## 出力

- `primary_type`
- カテゴリ別スコア
- `mixed`
- 根拠`evidence`
- 推奨シナリオ
- 推奨チェック
- unknowns
- シナリオ雛形
- パルス/ウィンドウ/トランザクション/レイテンシイベント

## C4シナリオ雛形

```powershell
python -m rtlsim classify rtl/top.sv rtl/controller.sv --template
```

雛形には、分類に応じた以下のステップを含む。

- CPU: 入力初期化、tick、memory_model、trap確認候補
- データパス: 入力初期化、tick、出力確認候補
- 制御/タイミング: 入力初期化、tick、done確認候補
- メモリ: 入力初期化、tick、readback確認候補

雛形はテスト確定済みではなく、具体的な信号値・メモリ語・期待値を埋める開始点である。

## C5波形イベント抽出

```powershell
python -m rtlsim run rtl/top.sv scenario.json --top top --events-json events.json
```

抽出内容:

- CPU: mem_valid/mem_readyの受理トランザクション、ifetch/store/read、リセット/trapパルス
- 制御/タイミング: start/done/busy/enable/hsync/vsyncのパルス
- データパス: input_validからoutput_validまでのレイテンシ

CPU転送判定はクロックエッジ直前の値を優先する。

## 次のフェーズ

- 仕様書/タイミングチャート生成用のMarkdown/Mermaid出力
- VCDと同じ観測位相を保証するゴールデン比較
- 多クロックドメイン対応
- 4値(X/Z)モデル
- parse失敗時のstatus=partial分類
