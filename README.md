# Learning Video Generator

朝のニュースについてChatGPTと話したことを、日本語ナレーション付きの解説動画にして、あとから振り返るためのプロジェクトです。

## このプロジェクトを始めたきっかけ

毎朝、ChatGPTが自分専用のニュースサイトを更新してくれる仕組みを作りました。記事を読んで気になったことは、その場でChatGPTに音声で質問します。何度かやり取りするうちに疑問が解けて、「なるほど」と思える。そこまではよかったのです。

ところが、話題が次々に広がるうちに、「今朝は何の話をしたんだっけ？」となることが増えました。サイトを開けば記事は読み返せます。そこに残っていないのが、自分が何を疑問に思い、どんな説明で納得したかです。

そこで、その朝のやり取りを短いニュース解説動画にまとめ、元の記事と一緒にサイトに残すことにしました。

ChatGPTの提案で動画生成サービスのHeyGenとの連携を試しましたが、当時の私の使い方では、動画を作り続けるには追加の費用が必要でした。一方、ChatGPTだけでも、追加料金なしで無音のモーショングラフィックスとナレーション原稿のテキストファイルまでは用意できました。

**この二つから、今の契約のままChatGPTの中で音声付きの動画を作れないだろうか。** Pythonの勉強も兼ねて、ChatGPTからスクリプトを実行し、原稿を日本語の音声に変えて映像に重ねる方法を試すことにしました。

その第一歩が、[P1で試した原稿と動画の受け渡し](docs/verification/p1.md)です。

## 12秒のサンプルで試す

「値上げ率が下がると、価格も下がる？」という問いを扱う[2場面の原稿](tests/fixtures/p1_narration.json)と[無音MP4](tests/fixtures/p1_silent.mp4)を同梱しています。Pythonの標準ライブラリだけで、原稿の読み込みと動画のコピーを試せます。

リポジトリのルートで次のコマンドを実行してください。

```bash
python tests/p1/verify_file_transfer.py --script tests/fixtures/p1_narration.json --video tests/fixtures/p1_silent.mp4 --output p1-output.mp4
```

`scene_count` が `2`、`copy_verified` が `true` なら成功です。`p1-output.mp4` を開くと、6秒後に問いから答えに切り替わります。P1の出力は無音です。再実行時は `--output` に別のファイル名を指定してください。

スマホから試す場合は、[通常のChatGPTでの実行手順](docs/verification/p1.md#p1-b-chatgpt環境での実機検証)に進んでください。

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
| [P2検証手順・結果](docs/verification/p2.md) | 実行環境の自動準備・再利用と、スマホでの確認手順 |
| [P3検証手順・結果](docs/verification/p3.md) | Meiの場面別WAV、試聴結果、通常のChatGPT向けの手順、公開条件 |
| [P3.5検証手順・結果](docs/verification/p35.md) | 1場面の原稿と無音MP4から音声付きMP4を作り、スマホで試す手順 |
| [原稿テンプレート](templates/narration_template.json) | JSON入力例 |

## 音声付き動画を生成するコマンド（設計案・未実装）

```bash
python generate_video.py --script narration.json --video silent.mp4 --output output.mp4
```

## 現在の状況

P0の基本設計レビューと[P1のファイル受け渡し検証](docs/verification/p1.md)が完了しました。通常のChatGPTで登録済みのPythonを別チャットから実行し、原稿の6場面を数え、コピーした無音MP4をiPhoneに保存して3分間の通し再生を確認しました。

[P2の実行環境の検証](docs/verification/p2.md)は2026年12月14日に完了しました。通常のChatGPTでは、既存のFFmpegとffprobeで12秒の動画を読み取れました。PyPIからの直接取得には失敗しましたが、[P2-D](docs/verification/p2-records.md#d)でプロジェクトに登録した配布ファイルから音声合成ライブラリと辞書を導入し、再インストールせずに使えることを確認しました。

[P2-Eの翌朝の検証](docs/verification/p2.md#e05-result)では、自宅PCを停止し、スマホで通常のChatGPTの新しいチャットを開きました。ファイルの再登録や手動構築、追加料金なしでMeiを読み込めました（E05相当で合格）。

[P3の日本語音声生成](docs/verification/p3.md)では、WindowsのCodexと通常のChatGPTで本編2場面の生成・試聴に合格しました。例文の「何円」を「なにえん」と読む点は今回の試作では許容し、[動画のWeb公開条件](docs/verification/p3.md#licenses)は保留しています。

[P3.5](docs/verification/p35.md)では、スマホから通常のChatGPTに指示し、1場面の原稿と無音MP4から6秒の音声付きMP4を作成できました。スマホで取得・再生し、ナレーションを語尾まで聞き取れました。追加料金や手動インストールは不要でした。次はP4で元の無音動画と画質・解像度・再生時間を比較します。

自動テストはリポジトリのルートで実行します。サンプル動画は不要です。

```bash
python -B -m unittest discover -s tests/p1 -v
python -B -m unittest discover -s tests/p2 -v
python -B -m unittest discover -s tests/p3 -v
python -B -m unittest discover -s tests/p35 -v
```
