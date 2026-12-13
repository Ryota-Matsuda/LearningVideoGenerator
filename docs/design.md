# 基本設計メモ v0.1

状態：Codexレビュー前の設計案。[要求・要件定義書](requirements.md) を優先する。以下の実装方式・名前・インターフェースは変更可能。

## 1. システム構成と処理フロー

```mermaid
flowchart TD
  subgraph A[ChatGPT 前工程]
    B[原稿 JSON]
    C[無音動画 MP4]
  end
  subgraph D[Learning Video Generator]
    E[実行インターフェース] --> F[環境確認・構築]
    F --> G[入力検証] --> H[場面単位の音声生成]
    H --> I[音声同期] --> J[動画合成]
    J --> K[出力検証] --> L[実行結果通知]
    G -.異常.-> X[構造化エラー]
    F -.異常.-> X
    H -.異常.-> X
    I -.異常.-> X
    J -.異常.-> X
    K -.異常.-> X
  end
  B --> E
  C --> E
  L --> M[ChatGPT 完成動画取得・掲載]
  X --> N[ChatGPT 修正・再実行または原因通知]
```

## 2. モジュール構成

| モジュール | 責任 | 技術候補 | 関連要件 |
|---|---|---|---|
| 実行制御 | CLI・処理順序・再試行制御 | Python | F09、F10 |
| 環境管理 | 依存関係確認・許可された導入 | Python、pip | F01 |
| 入力管理 | JSON・映像の読み込みと検証 | Python、ffprobe | F02、F03 |
| 音声生成 | 場面ごとの日本語音声生成 | Kokoro、AivisSpeech等 | F04、F09 |
| 音声同期 | 話速調整、無音追加、タイムライン構築 | FFmpeg、Python | F05 |
| 動画合成 | 音声と映像の合成・書き出し | FFmpeg | F06、F07 |
| 出力検証 | 形式・ストリーム・時間整合性の確認 | ffprobe、FFmpeg | F11 |
| 結果管理 | 成功・失敗結果、ログ | Python、JSON | F08、F12 |

音声合成エンジンは共通インターフェースで分離し、同期・合成側にエンジン固有処理を持ち込まない。実行環境固有の導入処理も分離する。

## 3. インターフェース案

入力例は [narration_template.json](../templates/narration_template.json) を参照。UTF-8のJSON、`scenes` 配列に `id`（一意）、`title`、`start_sec`、`end_sec`（秒単位の数値）、`narration`（読み上げ本文）を持つ。

検証案：必須項目・型・有限の秒数、開始時刻 >= 0、終了時刻 > 開始時刻、時系列順、重複なし、動画の範囲内、空でない本文。場面間の空白は無音とする案。端数処理・動画長の許容誤差は未確定。

```bash
python generate_video.py --script narration.json --video silent.mp4 --output output.mp4
```

正常終了の例：

```json
{"status":"success","output":"output.mp4"}
```

異常終了の例：

```json
{"status":"error","error_code":"SYNC_ERROR","scene_id":2,"target_duration_sec":40,"actual_duration_sec":55,"message":"原稿の短縮が必要です"}
```

CLIの終了コードは成功0、失敗は非0とする案。機械可読JSONを標準出力、診断ログを標準エラー等に分離する。出力パスは呼び出し元が取得可能なものとする。

## 4. 音声同期方式

映像タイムラインを固定し、場面ごとの開始・終了時刻を基準に音声を個別生成する。区間長 T = end_sec - start_sec、生成音声長 A とし、A > T の場合の必要速度倍率は A / T。許容範囲内ならピッチを極力維持して話速を調整し、短い場合は無音を補う。区間外にはみ出さないよう各音声を配置する。

例：30秒の場面に26秒の音声なら4秒の無音を追加。40秒の場面に44秒の音声なら1.1倍速に調整する案。話速上限を超える場合は原稿短縮を要求する。発話を途中で切って成功扱いにはしない。

## 5. 合成・検証・エラー処理

- 映像を再エンコードせずストリームコピーできる場合は優先し、MP4互換の音声形式を選ぶ。映像画質・解像度・再生時間を維持する。
- 一時出力に合成し、検証成功後に完成ファイルとして確定する案。
- ffprobeによるストリーム、長さ等の確認と、デコード試験、場面配置記録による時間整合性確認を検討する。内容の意味的な一致はタイムコード検証だけでは保証できないため、試作時に人間が視聴確認する。
- 入力・同期エラーはChatGPTによる修正、音声生成エラーは上限付き再試行、環境・合成・出力検証エラーは中断・通知。ChatGPT側の再実行にも上限を設ける案。
- ログには処理段階、場面ID、エラーコード等を記録し、秘密情報を含めない。
- 自動導入は許可された無料の依存関係に限定する。課金が必要なサービスへの自動切り替えは行わない。

## 6. リポジトリ構成案

```text
learning-video-generator/
  README.md
  requirements.txt
  generate_video.py
  src/
    environment.py
    input_validator.py
    tts_engine.py
    audio_sync.py
    video_composer.py
    output_validator.py
    result.py
  templates/
    narration_template.json
  tests/
  docs/
    requirements.md
    traceability.md
    design.md
    development_plan.md
```

Pythonコード等は今後作成する。モデルの保管・配布方法はライセンス、容量、実行環境の制約を踏まえて決定する。

## 7. 未確定事項

| 項目 | 決定方法 |
|---|---|
| 音声合成エンジン | 日本語生成・料金・ライセンス・環境適合の検証 |
| 話速上限 | 実際の音声の聞き取りやすさ |
| 同期許容誤差 | 動画・音声の時間精度と視聴評価 |
| 再試行回数 | 試作時の失敗パターン評価 |
| 実行環境 | ChatGPTを優先し、制約時はGitHub Actions等を検討 |
| 依存関係・モデル管理 | 新規セッションでの再現性検証 |

MCP・外部アップロード機能は将来拡張候補。開発順序は [development_plan.md](development_plan.md) を参照。
