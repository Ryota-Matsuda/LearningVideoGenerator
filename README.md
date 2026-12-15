# Learning Video Generator

朝のニュースについてChatGPTと話したことを、日本語ナレーション付きの解説動画にして、あとから振り返るためのプロジェクトです。

**2026年12月14日、スマホから通常のChatGPTに指示して、6秒の日本語音声付きMP4を作成・再生できました。** 追加料金や手動インストールは不要でした。

**12月16日、単一場面の動画合成・品質確認（P4）が完了しました。** 通常のChatGPT版とWindows版の両方で、音声を加えても全144フレームの画素と表示時刻が変わらず、解像度960×540と再生時間6秒が保たれました。

**同日、場面単位の同期（P5）が完了しました。** Windowsと通常のChatGPTで、2場面の音声配置、話速調整、場面間の0.45秒の空白を確認しました。利用者による視聴も、語尾の聞き取りと場面の切り替えを含む3項目すべて合格しました。

- [スマホで音声付き動画を作る（P3.5）](docs/verification/p35.md#chatgpt)
- [画質・再生時間の検証結果（P4）](docs/verification/p4.md#results) · [再検査の手順](docs/verification/p4.md#windows)
- [2場面の同期結果（P5）](docs/verification/p5.md#results) · [スマホで試す手順](docs/verification/p5.md#chatgpt)
- [開発計画](docs/development_plan.md) · [要件ごとの確認状況](docs/traceability.md#evidence)

## このプロジェクトを始めたきっかけ

毎朝、ChatGPTが自分専用のニュースサイトを更新してくれる仕組みを作りました。記事を読んで気になったことは、その場でChatGPTに音声で質問します。何度かやり取りするうちに疑問が解けて、「なるほど」と思える。そこまではよかったのです。

ところが、話題が次々に広がるうちに、「今朝は何の話をしたんだっけ？」となることが増えました。サイトを開けば記事は読み返せます。そこに残っていないのが、自分が何を疑問に思い、どんな説明で納得したかです。

そこで、その朝のやり取りを短いニュース解説動画にまとめ、元の記事と一緒にサイトに残すことにしました。

ChatGPTの提案で動画生成サービスのHeyGenとの連携を試しましたが、当時の私の使い方では、動画を作り続けるには追加の費用が必要でした。一方、ChatGPTだけでも、追加料金なしで無音のモーショングラフィックスとナレーション原稿のテキストファイルまでは用意できました。

**この二つから、今の契約のままChatGPTの中で音声付きの動画を作れないだろうか。** Pythonの勉強も兼ねて、ChatGPTからスクリプトを実行し、原稿を日本語の音声に変えて映像に重ねる方法を試すことにしました。

その第一歩が、[P1で試した原稿と動画の受け渡し](docs/verification/p1.md)です。

## サンプルを試す

### 日本語音声付きMP4を作る（P3.5・6秒）

[1場面の原稿](tests/fixtures/p35_narration.json)と[無音MP4](tests/fixtures/p35_silent.mp4)を使い、Meiが「今年の値上げ率は五パーセント。価格は千百五十五円に上がります。」と読み上げます。

[通常のChatGPTでの手順](docs/verification/p35.md#chatgpt)に必要な登録ファイルと指示文があります。Windowsでは[ローカルでの手順](docs/verification/p35.md#windows)を使います。生成した動画やモデルはリポジトリに含めていません。

### 原稿の読み込みと無音MP4のコピーを試す（P1・12秒）

「値上げ率が下がると、価格も下がる？」という問いを扱う[2場面の原稿](tests/fixtures/p1_narration.json)と[無音MP4](tests/fixtures/p1_silent.mp4)を同梱しています。Pythonの標準ライブラリだけで、原稿の読み込みと動画のコピーを試せます。

リポジトリのルートで次のコマンドを実行してください。

```bash
python tests/p1/verify_file_transfer.py --script tests/fixtures/p1_narration.json --video tests/fixtures/p1_silent.mp4 --output p1-output.mp4
```

`scene_count` が `2`、`copy_verified` が `true` なら成功です。`p1-output.mp4` を開くと、6秒後に問いから答えに切り替わります。P1の出力は無音です。再実行時は `--output` に別のファイル名を指定してください。

スマホから試す場合は、[通常のChatGPTでの実行手順](docs/verification/p1.md#p1-b-chatgpt環境での実機検証)に進んでください。

## 目標とするシステムの範囲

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

- 既存契約以外の追加料金ゼロ、自宅PCの起動不要、スマートフォンからChatGPTに指示するだけで利用できることを目指します。
- 試作ではPythonからpyopenjtalk-plusとMeiで音声を生成し、FFmpegとffprobeで合成・検査します。通常のChatGPTでは登録済みの配布ファイルから音声環境を準備します。
- [P2のスマホ検証](docs/verification/p2.md#e05-result)で自宅PCを停止した状態でのモデル読み込みを確認しました。動画生成まで含めた別日・別チャットでの再現性はP7で確認します。
- 上限付きの再試行と[生成動画のWeb公開条件](docs/verification/p3.md#licenses)は引き続き検証します。
- 処理本体は実行環境から独立させます。MCPやアップロード機能は将来の拡張候補です。
- GitHubで管理し、Codexを設計レビュー・実装・テストに活用します。

## ドキュメント

| ファイル | 内容 |
|---|---|
| [要求・要件定義](docs/requirements.md) | 確定した基本要求・機能・非機能要件 |
| [トレーサビリティ](docs/traceability.md) | 要求と要件、検証観点の対応 |
| [基本設計](docs/design.md) | 試作の実装範囲と本体の設計案 |
| [開発計画](docs/development_plan.md) | 段階的な技術検証と完了条件 |
| [P1検証手順・結果](docs/verification/p1.md) | Python実行・ファイル受け渡しの環境別の記録 |
| [P2検証手順・結果](docs/verification/p2.md) | 実行環境の自動準備・再利用と、スマホでの確認手順 |
| [P3検証手順・結果](docs/verification/p3.md) | Meiの場面別WAV、試聴結果、通常のChatGPT向けの手順、公開条件 |
| [P3.5検証手順・結果](docs/verification/p35.md) | 1場面の原稿と無音MP4から音声付きMP4を作り、スマホで試す手順 |
| [P4検証手順・結果](docs/verification/p4.md) | 合成前後の全144フレームの画素・表示時刻と音声付きMP4の再生確認 |
| [P5検証手順・結果](docs/verification/p5.md) | 2場面の話速調整、音声配置、空白の検査とスマホでの視聴手順 |
| [原稿テンプレート](templates/narration_template.json) | JSON入力例 |

## 自動テスト

自動テストはリポジトリのルートで実行します。P5までの73件は、同梱ファイルとPython 3.11以上の標準ライブラリで実行できます。

```bash
python -B -m unittest discover -s tests/p1 -v
python -B -m unittest discover -s tests/p2 -v
python -B -m unittest discover -s tests/p3 -v
python -B -m unittest discover -s tests/p35 -v
python -B -m unittest discover -s tests/p4 -v
python -B -m unittest discover -s tests/p5 -v
```
