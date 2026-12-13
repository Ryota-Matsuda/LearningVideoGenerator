# Learning Video Generator

ChatGPTとの対話で得た知識を、音声付きの学習動画として蓄積し、効率的に復習できるようにするプロジェクトです。対話後の動画制作を自動化します。

## システム境界

```mermaid
flowchart LR
  subgraph A[ChatGPT 前工程]
    B[ナレーション原稿 JSON]
    C[無音動画 MP4]
  end
  subgraph D[Learning Video Generator]
    E[日本語音声生成] --> F[場面単位の同期] --> G[動画合成・検証]
  end
  B --> E
  C --> F
  G --> H[音声付き MP4]
  H --> I[ChatGPTによるサイト掲載 対象外]
```

入力はタイムコード付きJSONと無音MP4、出力は映像と日本語ナレーションが同期したMP4です。対話、原稿・無音映像の作成、字幕生成、サイト掲載は本システムの対象外です。

## 開発方針

- 既存契約以外の追加料金ゼロ、自宅PCの起動不要、スマートフォンからChatGPTに指示するだけで利用できることを目指す。
- Pythonを処理制御に、FFmpeg/ffprobeを動画・音声処理の候補にする。音声合成エンジンは検証で選定する。
- ChatGPTのプロジェクトにスクリプトを登録して実行可能性を最初に確認する。制約があればGitHub Actionsや無料クラウドを検討する。
- 処理本体は実行環境から独立させる。MCPやアップロード機能は将来の拡張候補とする。
- GitHubで管理し、Codexによる設計レビュー・実装・テストを活用する。

## ドキュメント

| ファイル | 内容 |
|---|---|
| [要求・要件定義](docs/requirements.md) | 確定した基本要求・機能・非機能要件 |
| [トレーサビリティ](docs/traceability.md) | 要求と要件、検証観点の対応 |
| [基本設計](docs/design.md) | P0レビューを反映した設計案 |
| [開発計画](docs/development_plan.md) | 段階的な技術検証と完了条件 |
| [P1検証手順・結果](docs/verification/p1.md) | Python実行・ファイル受け渡しの環境別の記録 |
| [原稿テンプレート](templates/narration_template.json) | JSON入力例 |

## 利用方法（設計案・未実装）

```bash
python generate_video.py --script narration.json --video silent.mp4 --output output.mp4
```

## 現在の状況

P0の基本設計レビューは完了しました。P1では、Codexで原稿JSONの場面数取得と無音MP4のコピーを確認しました。通常のChatGPTでの別チャット実行とスマートフォンでの取得・再生は未確認です。

[P1検証用スクリプト](tests/p1/verify_file_transfer.py) はPython標準ライブラリだけで動作します。音声付き動画を生成する本体は未実装です。

自動テストはリポジトリのルートで実行します。サンプル動画は不要です。

```bash
python -B -m unittest discover -s tests/p1 -v
```
