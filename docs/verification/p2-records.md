# P2 実行環境の検証記録

[検証結果と現在の手順](p2.md)に戻る。ここでは2026年12月13日（日本時間）の実行条件と照合値を保存する。B〜Dはオフライン導入を選ぶまでの記録。E05だけを試す場合は[スマホ向けの指示文](p2.md#e05)を使う。

- Codexでの準備　[仮想環境](#codex)・[Linux用wheelの取得](#wheels)・[Windowsでのモデル読み込み](#windows-model)
- 通常のChatGPTでの実機検証　[B 動画と直接取得](#b)・[C 既存環境の調査](#c)・[D オフライン導入](#d)・[E モデルの照合](#hashes)
- [取得元と利用条件](#licenses)

<a id="codex"></a>

## Codexでの準備と事前検証（Windows）

### P2-A 新しい仮想環境での再現

初回は次の例をそのまま実行できる。再試験では `venv` と `fresh` に未使用の名前を指定する。既存の環境は削除しなくてよい。

```powershell
python -B -m venv .p2-work/venv
.p2-work/venv/Scripts/python.exe -B tests/p2/verify_environment.py --check --model --cache .p2-work/fresh --video tests/fixtures/p1_silent.mp4
.p2-work/venv/Scripts/python.exe -B tests/p2/verify_environment.py --setup --model --cache .p2-work/fresh --video tests/fixtures/p1_silent.mp4
.p2-work/venv/Scripts/python.exe -B tests/p2/verify_environment.py --setup --model --cache .p2-work/fresh --video tests/fixtures/p1_silent.mp4
.p2-work/venv/Scripts/python.exe -B tests/p2/verify_environment.py --check --model --cache .p2-work/fresh --video tests/fixtures/p1_silent.mp4
```

最初の確認で未導入を検知し、次の実行で自動導入、残り2回で再利用できれば成功。pipのダウンロードキャッシュは無効にしている。仮想環境でもOSのPATHは共有されるため、既存のFFmpegがあればその利用を記録する。

**P2-A・Bの結果の読み方**　`--check` はインストールせずに現状を調べる。導入前に不足があれば終了コードは `1` になる。`--setup` は不足分を準備して同じ確認を行う。モデルを含めるには `--model` を追加する。

| JSONで見る場所 | 判定の目安 |
|---|---|
| `status` と終了コード | 指定した全項目が成功すると `success`、終了コード `0`。失敗は `error`、終了コード `1` |
| `checks` 内の各項目の `source` | `installed` は今回導入、`reused` は専用保存先から再利用、`PATH` は既存コマンドを使用。`tools` は専用の動画ツールを使用 |
| `checks.ffmpeg.decoded_frames` と `checks.ffprobe` | 同梱版は288フレーム、12秒、960×540、24 fps、音声0。動画が変化した場合は別の試料として記録 |
| `model_requested` と `checks.model` | `true` で、モデルの照合と読み込みが成功し `sample_rate_hz=48000`。モデル指定なしの成功は基本環境のみ |
| 失敗した項目 | `stage`、`error_code`、`message`、`suggested_action` で工程、種類、原因、対処を確認 |

| ID | 合格条件 | 判定と根拠 |
|---|---|---|
| A01 | Python・OS・CPUの情報を取得 | 合格。Python 3.13.14、pip 26.1.2、Windows AMD64、論理CPU数16 |
| A02 | FFmpegで最後まで読み取れる | 合格。6.0で288フレーム、処理終了を確認 |
| A03 | ffprobeで長さとストリームを取得 | 合格。6.0で12.0秒、H.264、960×540、24 fps、映像1、音声0 |
| A04 | 未導入のライブラリを自動導入し、読み込める | 合格。TinyTag 2.3.2を読み込み、版を照合 |
| A05 | モデルを取得しエンジンで読み込める | 合格。Meiは862,503バイト。SHA-256一致。HTSEngineが48,000 Hzを返した |
| A06 | 2回目に再導入を省ける | 合格。3項目とも `reused`。再度のデコード・モデル読み込みも成功 |
| A07 | 新規仮想環境と空の保存先で再現できる | 合格。上記の4コマンド（仮想環境作成後）を順に実行 |
| A08 | 導入失敗・破損を検知する | 合格。未導入時のエラーJSON、模擬した導入失敗とモデル破損を自動テストで確認 |
| A09 | 固定のWindowsパスを使わず、依存の版を変更できる | 合格。保存先を変更して実行。設定の版を変えると既存の保存先を使い回さないことをテスト。別エンジンへの交換は未検証 |
| A10 | 費用・ライセンス・Web公開条件を確認する | 一部確認。[取得元と利用条件](#licenses)を記録。生成音声を含む動画の公開条件はP3で確認 |

新規導入時の `prepare_sec` はTinyTag 3.906秒、動画ツール21.671秒、モデルと付属ライブラリ25.936秒。モデルの準備と読み込みを合わせた `seconds` は初回27.657秒、再実行0.327秒。いずれも今回の観測値で、合格基準には使わない。

<details>
<summary>自動テスト12件の内容と該当メソッド</summary>

[EnvironmentTests](../../tests/p2/test_p2.py) のメソッドごとに1件と数える。異常系は意図した失敗を検出できれば合格。

| 確認したこと | 該当メソッド（全件合格） |
|---|---|
| 未導入の確認だけでは保存先を作らずエラーJSONを返す | [test_check_does_not_install](../../tests/p2/test_p2.py#L39) |
| モードの省略と両方の指定を拒否する | [test_required_mode](../../tests/p2/test_p2.py#L50) |
| 動画欠落・空動画・設定不足で導入を始めない | [test_invalid_inputs_prevent_setup](../../tests/p2/test_p2.py#L55) |
| 不正な版・ハッシュ・取得元を拒否する | [test_reject_invalid_pins](../../tests/p2/test_p2.py#L65) |
| 同じ指定だけ再利用し、版変更時は分離する | [test_setup_reuses_only_matching_pins](../../tests/p2/test_p2.py#L74) |
| 導入失敗後に途中のデータを残さない | [test_failed_install_is_not_reused](../../tests/p2/test_p2.py#L95) |
| 同名の起動用プログラムと本体を区別する | [test_native_binary_over_launcher](../../tests/p2/test_p2.py#L101) |
| 映像0フレームや途中終了を成功にしない | [test_decode_needs_final_progress](../../tests/p2/test_p2.py#L110) |
| 長さの違い、音声付き、映像なしを検出する | [test_probe_fixture_properties](../../tests/p2/test_p2.py#L118) |
| 警告付きで読み込めるモデルと破損モデルを区別する | [test_model_integrity_and_warning](../../tests/p2/test_p2.py#L128) |
| PATH優先、モデル省略、フレーム数不一致を確認する | [test_path_tools_and_optional_model](../../tests/p2/test_p2.py#L142) |
| 子プロセスのエラー内のURLを伏せる | [test_error_masks_url](../../tests/p2/test_p2.py#L156) |

</details>

- **動画ツールの所在を毎回確認する。** P1で使ったFFmpeg 7.1は一時フォルダにあり、今回のPATHにはなかった。Windowsで導入したパッケージには同名の起動用プログラムもあった。初回はそちらを選んで失敗したため、同梱の実行ファイルを直接起動するよう修正した。

### P2-C 環境調査の事前テスト

Python 3.11以上でリポジトリのルートから実行する。P2-Cの[自動テスト8件](../../tests/p2/test_inspect_environment.py)と既存P2の12件、P1の9件が合格した。

```bash
python -B -m unittest discover -s tests/p2 -v
python -B -P tests/p2/inspect_environment.py --config tests/p2/dependencies.json
```

WindowsのPython 3.13.14で次の2条件を試した。2回目はそのプロセスだけで `PYTHONPATH` にP2-Aのライブラリ・モデルの保存先を、`PATH` に動画ツールのフォルダを追加した。

| 条件 | 検出結果 | Meiの次の段階 |
|---|---|---|
| 通常のWindows環境 | NumPy 2.3.4を読み込み。pyopenjtalk-plus、Mei、辞書等は未検出 | P2-D。NumPyは設定の2.2.6と異なるため要確認 |
| P2-Aの保存先を参照 | 5ライブラリの読み込み、HTSEngineの呼び出し口、MeiのSHA-256一致、辞書2種、FFmpeg・ffprobe 6.0を確認 | P2-E。不足・要確認とも0件 |

<a id="wheels"></a>

### P2-D 通常のChatGPT用の配布ファイルを取得する

リポジトリのルートで、インターネットに接続できるPCから実行する。**P2-E用には次の1コマンドで取得した3本だけを使う。** 対象は実機で確認したCPython 3.13、Linux x86_64。Windows用のwheelは登録しない。

```bash
python -B -m pip --isolated --disable-pip-version-check download --no-deps --only-binary=:all: --index-url https://pypi.org/simple --platform manylinux_2_28_x86_64 --platform manylinux_2_24_x86_64 --python-version 3.13 --implementation cp --abi cp313 --abi abi3 --dest .p2-work/p2-d-audio pyopenjtalk-plus==0.4.1.post7 SudachiPy==0.7.0 SudachiDict-core==20261015
```

`.p2-work/p2-d-audio/` にある3本の合計は109,514,232バイト。Git管理外のため、別のPCで準備する場合は再取得し、[設定](../../tests/p2/dependencies.json)のSHA-256と照合する。

| パッケージ | バイト数 | 含まれるもの | 対応タグの例 |
|---|---:|---|---|
| pyopenjtalk-plus 0.4.1.post7 | 30,817,990 | Pythonライブラリ、HTS Engine、Mei、Open JTalk辞書 | `cp313-cp313-manylinux_2_28_x86_64` |
| SudachiPy 0.7.0 | 1,758,941 | 日本語解析ライブラリ | `cp310-abi3-manylinux_2_28_x86_64` |
| SudachiDict-core 20261015 | 76,937,301 | Sudachi辞書 | `py3-none-any` |

D01〜D03を再現する場合だけTinyTagも取得する。

```bash
python -B -m pip --isolated --disable-pip-version-check download --no-deps --only-binary=:all: --index-url https://pypi.org/simple --dest .p2-work/p2-d-chatgpt tinytag==2.3.2
```

| 試したこと | 結果 |
|---|---|
| Windows CPython 3.13.14、TinyTag | オフライン導入と再利用に成功。pip実行は初回1回、再利用時0回 |
| Windows用の音声合成ライブラリと検証用NumPy 2.3.5 | 導入・再利用とも成功。Open JTalk辞書の初期化、Sudachi辞書による「日本語」の解析、HTSEngineの呼び出し口、MeiのSHA-256一致を確認 |
| 通常のChatGPT向けのLinux用3本 | `--verify-only` で各wheelのSHA-256を照合。内包ファイルとMeiのSHA-256も別途確認。Linuxでの導入・実行は[通常のChatGPTで確認](#d) |
| [P2-D自動テスト](../../tests/p2/test_verify_offline.py) | 8件合格。欠落・破損・設定不一致、外部取得の無効化、途中失敗、再利用などを確認。P2全28件とP1全9件が合格 |

pyopenjtalk-plusの配布情報にあるNumPyの条件は `>=1.24.0`。2.3.5はこの範囲に入り、通常のChatGPTでもD04の処理に成功した。

<a id="windows-model"></a>

### P2-E Windowsでのモデル読み込み

Windows、CPython 3.13.14、NumPy 2.3.5を使用。Windows用wheel 2本と共通の辞書wheelを指定し、各回のモデル読み込みは別プロセスで行った。

| 事前テスト | 準備方法 | pip | HTSEngineの応答 | 所要時間 |
|---|---|---:|---:|---:|
| E01 | 初回導入 | 1回 | 48,000 Hz | 3.446秒 |
| E02 | 同じ保存先を再利用 | 0回 | 48,000 Hz | 0.952秒 |
| E03 | 一時的な空の保存先に再構築 | 1回 | 48,000 Hz | 3.505秒 |

通常の保存先は作業フォルダ内の `.p2-cache/p2e`。E03用の一時フォルダは検証後に削除する。既存の保存先と未使用の保存先でE04・E05用の処理も動作確認したが、いずれも同じ日のWindows上での試験。別日や別チャットの実機判定には含めない。任意機能のONNX Runtimeに関する警告は `notices` に残した。

P2-Eの[自動テスト7件](../../tests/p2/test_verify_model.py)を含むP2全35件、P1全9件が合格。モデル破損、異常な周波数、再利用時の不要な再導入、途中失敗の記録などを確認した。

リポジトリのルートで、使用中のPythonからNumPyを読み込める状態にし、OSに対応する3本のwheelを `--wheels` の後に指定する。以下は事前検証時のWindows用配置例。通常のChatGPTでは同じ場所にある3本を自動検出する。

```powershell
python -B -m unittest discover -s tests/p2 -v
python -B -P tests/p2/verify_model.py --case initial --cache .p2-work/e1 --wheels .p2-work/d-windows/pyopenjtalk_plus-0.4.1.post7-cp313-cp313-win_amd64.whl .p2-work/d-windows/sudachipy-0.7.0-cp310-abi3-win_amd64.whl .p2-work/p2-d-audio/sudachidict_core-20261015-py3-none-any.whl
```

## 通常のChatGPTでの実機検証（Linux）

- 通常のChatGPTのChatモードで、プロジェクトに登録したスクリプトを実行する。Codexでの準備・事前テストと、通常のChatGPTでの結果は別々に記録する。
- 各回の実施日時、端末、自宅PCの状態、チャットの区別、実行コマンド、終了コード、JSON、所要時間、使用ファイルのSHA-256を残す。操作条件が分からない場合は「未確認」とする。認証情報や環境変数の一覧は残さない。
- 取得、導入、読み込み、再利用を個別に判定する。失敗時は工程と原因を記録し、実行できなかった後続項目は「未実施」とする。代替コード、手動導入、有料サービスによる補完は行わない。

**C〜EではChatGPT側の外部通信に依存しない。** [OpenAIのデータ分析に関する説明](https://help.openai.com/en/articles/8437071-data-analysis-with-chatgpt)によると、データ分析用のPythonから外部へのWebリクエストは行えない。今回の名前解決失敗はこの制約と整合する。

<a id="b"></a>

### P2-B 動画の読み取りとPyPIからの直接取得

<details>
<summary>初回に使った手順と指示文（工程2で停止）</summary>

1. 同じChatGPTプロジェクトに [verify_environment.py](../../tests/p2/verify_environment.py) と [dependencies.json](../../tests/p2/dependencies.json) を登録する。自動テスト用のファイルは不要。
2. スマホでそのプロジェクトの**別チャット**を開き、[p1_silent.mp4](../../tests/fixtures/p1_silent.mp4) を直接添付する。自宅PCの停止を確認できた回はその旨を記録する。
3. 次の指示文を送る。

```text
P2の実機検証です。プロジェクトに登録済みの verify_environment.py と dependencies.json をそのまま使い、添付の p1_silent.mp4 で試してください。代替コードの作成、手動インストール、有料サービス、入力動画の外部送信は行わないでください。

同じ作業フォルダで毎回 python -B verify_environment.py に --config で登録したJSON、--video で添付動画を指定し、次の順に実行してください。ファイルのパスは実際の保存場所に合わせてください。
1. --check で導入前の状態を確認。未導入による終了コード1は想定内です。
2. --setup で基本環境を準備。許可された範囲でスクリプトによるPyPIからの取得を認めます。
3. 2が成功したら --setup --model でモデルを読み込んでください。
4. 3が成功したら --setup --model をもう一度実行し、再利用を確認してください。

各回の実行コマンド、終了コード、標準出力のJSON全文を、まとめてダウンロードできるテキストで返してください。チャットにも各回の成否、installed / reused / PATH の内訳、警告、停止した工程と原因を示してください。登録ファイルを取得できない場合、入力エラー、導入失敗、実行制限があればそこで止め、確認できた範囲を報告してください。認証情報は含めないでください。
```

4. 返された実行記録を保存する。実施日、端末、モード、自宅PCの稼働状態、手動作業や追加料金の有無も記録する。初回で止まった場合も、返されたエラーを残す。
5. 当初は別チャット・別日にも繰り返す予定だった。初回の停止を受け、この確認はEに移した。

</details>

<details>
<summary>Codexで検証したファイルとの照合方法</summary>

`script_sha256`、`config_sha256`、`video_sha256` を次の順で比べる。スクリプトや設定が違う場合は、更新や改行変換の有無を確認する。入力動画だけ違う場合は、添付前とPythonが受け取った動画の長さ、解像度、フレーム数を別々に記録する。

```text
verify_environment.py  70e0dffdfde862c7cc4fa43ea8fa3364cda93d2d1fdc8be95d9c5cb5bbca1e7b
dependencies.json      55ea78747db657faacaa2574d68fa7f362ffc0c3b4824e93b7c70418f14d6ef1
p1_silent.mp4          ab59e4a1ae7df88c51f9065cf5b7c48228b76b5724a3c9513ccc6cf81df5648a
```

```powershell
Get-FileHash tests/p2/verify_environment.py,tests/p2/dependencies.json,tests/fixtures/p1_silent.mp4
```

</details>

**初回は工程2で停止。** 2026年12月13日22時36分（日本時間）、通常のChatモードで実施した。提供された `p2_execution_log_20261213_2236.txt` の2件のJSONを解析し、スクリプト、設定、動画のSHA-256をCodex側で再計算した。両工程で3ファイルとも上記の原本と一致した。

| 工程 | 終了コード | 確認できたこと |
|---|---|---|
| 1. `--check` | 1 | TinyTagがP2専用保存先にないことを検出。導入前の想定内の結果 |
| 2. `--setup` | 1 | pipがTinyTag 2.3.2を取得できず、10.168秒で `LIBRARY_ERROR`。動画ツールは両方成功 |
| 3・4. `--setup --model` | 未実行 | 手順に従い停止。両実行とも `model_requested=false` で、モデルの検査結果はない |

| ID | 合格条件 | 関連要件 | 結果 |
|---|---|---|---|
| B01 | スマホから登録済みのスクリプトと設定を使い、両方のSHA-256が一致する | N03、N05 | 一部確認。登録済みの2ファイルは一致、操作端末は未確認 |
| B02 | Pythonの版、OS、CPUアーキテクチャを取得できる | F01、N06 | 合格。Python 3.13.5、Linux x86_64、pip 25.1.1 |
| B03 | FFmpegで動画を最後までデコードできる | F01 | 合格。両工程で288フレーム |
| B04 | ffprobeで長さと映像・音声の情報を取得できる | F01 | 合格。12秒、H.264、960×540、24 fps、288フレーム、音声0 |
| B05 | TinyTagを準備し、指定した版を読み込める | F01、N03 | 不合格。PyPIからの取得に失敗 |
| B06 | モデルを取得し、SHA-256照合後にエンジンで読み込める | F01、N07 | 未実施 |
| B07 | 同じ環境で再導入せず再利用できる | F01、N03 | 未実施 |
| B08 | 別チャットで再利用または自動再構築により成功する | N05 | 未実施 |
| B09 | 別の日にも同じ手順で成功する | N04、N05 | 未実施 |
| B10 | 自宅PC停止中にスマホで追加料金・手動構築なしに実行できる | N01、N03、N04 | 判定保留。手動導入・有料サービスの利用なし。端末・自宅PCの状態は未確認で、構築も未完了 |

<details>
<summary>工程2のエラーと、ログから判定できる範囲</summary>

作業場所は両工程とも `/mnt/data/p2_run`。FFmpegとffprobeは両方とも `7.1.5-0+deb13u1` で `source=PATH`。既存の実行ファイルを呼び出せたため、`ffmpeg-binaries` の導入は不要だった。

pipが `/simple/tinytag/` に接続しようとした時の記録を抜粋する。

```text
[Errno -3] Temporary failure in name resolution
ERROR: No matching distribution found for tinytag==2.3.2
```

接続先の名前をIPアドレスに変換できず、配布ファイルの一覧を取得できなかった。[TinyTag 2.3.2](https://pypi.org/project/tinytag/2.3.2/) のPython 3向け配布ファイルは公開されている。[pyopenjtalk-plus 0.4.1.post7](https://pypi.org/project/pyopenjtalk-plus/0.4.1.post7/) にもCPython 3.13・Linux x86-64向けの配布ファイルがある。登録した配布ファイルからの導入は[D](#d)で検証した。

[検証スクリプト](../../tests/p2/verify_environment.py)は子プロセスの標準エラーの末尾600文字だけを返す。冒頭に残った `RemoteError` の発生元や名前解決失敗との関係は特定できない。Pythonライブラリの確認先もP2専用フォルダに限られるため、環境に最初から入っていたライブラリの有無は不明。

</details>

<a id="c"></a>

### P2-C 導入済みの環境を調べる

ChatGPT側で何も追加せずに使えるものを調べる。Bの確認先はP2専用フォルダに限られていたため、今回は通常のPythonから見えるライブラリも対象にする。

1. [inspect_environment.py](../../tests/p2/inspect_environment.py) を通常のChatGPTのプロジェクトに登録する。[dependencies.json](../../tests/p2/dependencies.json) はP2-Bの登録分をそのまま使う。
2. スマホで同じプロジェクトの**別チャット**を開く。通常のChatモードで次の指示文を送る。

```text
P2-Cの実機検証です。プロジェクトに登録済みの inspect_environment.py と dependencies.json をそのまま使ってください。外部通信、パッケージの導入、代替コードの作成、P2-Bの再実行は不要です。

書き込み可能な作業フォルダから、次のコマンドを実行してください。ファイルのパスは実際の登録ファイルに合わせ、出力先に同名ファイルがある場合は別名にしてください。
python -B -P inspect_environment.py --config dependencies.json > p2c_report.json

標準出力のJSONを省略せず p2c_report.json のダウンロードリンクで返してください。チャットには実行コマンド、終了コード、Pythonと動画ツールの版、Meiに必要なものの不足・要確認項目、ほかの音声合成候補をまとめてください。パッケージが見つからなくても追加導入せず、そのまま報告してください。登録ファイルを取得できない場合や実行できない場合は、停止した工程と原因を報告してください。認証情報は含めないでください。
```

3. 返された `p2c_report.json` を保存し、実際に操作した端末と自宅PCの状態を別途記録する。Pythonから取得するOSやCPUは実行環境の情報で、操作端末を示すものではない。

**2026年12月13日、通常のChatモードでC01〜C04の調査に合格。** 終了コード0、`status=success`、1.483秒。提供された実機報告の2ファイルのSHA-256は、Codexで再計算した値と一致した。以下は貼り付けられた報告に基づく。元の `p2c_report.json` 全文、操作端末、自宅PCの状態は未確認。

| ID | 実機で確認できたこと |
|---|---|
| C01 | Linux x86_64、glibc 2.41、CPython 3.13.5、pip 25.1.1、空き約32 GB。`/mnt/data` に書き込み可能 |
| C02 | FFmpeg・ffprobe 7.1.5、eSpeak 1.48.15が起動。eSpeakの日本語音声は一覧に出ず、Open JTalkコマンドとeSpeak NGは未検出 |
| C03 | NumPy 2.3.5は読み込み成功。pyopenjtalk-plus、SudachiPy、SudachiDict-core、TinyTagは未検出。gTTS、pyttsx3、SpeechBrainは候補名のみで日本語合成は未検証 |
| C04 | 調査範囲内でMei、Open JTalk辞書、Sudachi辞書を検出できず、HTSEngineの呼び出し可否は未確認 |

Mei用の不足分はパッケージ3件、モデル1件、辞書2件。設定のNumPy 2.2.6と実機の2.3.5の違いは、既存版を変更せずD04で確認した。

<details>
<summary>調査対象、JSONの読み方、照合値</summary>

| ID | 調べる対象 | 記録する内容 |
|---|---|---|
| C01 | 実行環境 | 端末、登録ファイルの一致、OS、CPU、Python・pipの版、対応する配布形式、空き容量、作業先への書き込み可否 |
| C02 | 外部実行ツール | FFmpeg・ffprobeと音声合成コマンドの有無、起動可否、バージョン |
| C03 | Pythonライブラリ・辞書 | pyopenjtalk-plus、NumPy、SudachiPy、SudachiDict-core、TinyTagの版と読み込み結果。ほかの音声合成候補も一覧から抽出 |
| C04 | エンジンとモデル | HTS Engineを呼べるか、Meiやほかの日本語モデル・辞書があるか。候補ごとに使用可能なもの、不足分、確認不能なものを整理 |

| JSONの項目 | 読み方 |
|---|---|
| `environment`、`tools` | 実行環境、書き込み可否、代表的な対応wheelタグ、PATH上で起動を試した外部ツール。タグが取得できなければ `null` |
| `packages`、`libraries` | Pythonから見える配布名と版の一覧、個別の読み込み結果。`available` は読み込み成功、`missing` は未検出、`import_error` は読み込み失敗、`unknown` は確認不能 |
| `resources` | パッケージ内のMeiと辞書ファイルの有無。MeiはSHA-256も照合 |
| `candidate_packages`、`hts_voice_filenames` | 名称や既知の保存場所から抽出した候補。日本語対応や動作は未判定。端末全体のファイル検索は行わない |
| `mei_plan` | `missing` は不足分、`review` は版の差やエラーなどの要確認項目。`next_step` はMeiに限った目安。Dへ進む場合も、要確認項目は導入前に切り分ける |

登録した2ファイルが同一かどうかはJSON内の `script_sha256`、`config_sha256` を次の値と比較する。

```text
inspect_environment.py  0b8d9b73966df694b9876dd70d1cddcfb97ee64e9ca698048fbc7bc1c5418a83
dependencies.json       55ea78747db657faacaa2574d68fa7f362ffc0c3b4824e93b7c70418f14d6ef1
```

</details>

<a id="d"></a>

### P2-D 不足分をオフラインで導入する

[配布ファイルの取得方法](#wheels)に従い、まずTinyTag、次に音声合成用の3本を試す。P2-Cの [dependencies.json](../../tests/p2/dependencies.json) はそのまま使う。

| 手順 | プロジェクトに追加するもの | 確認内容 |
|---|---|---|
| ① D01〜D03 | [verify_offline.py](../../tests/p2/verify_offline.py) と `tinytag-2.3.2-py3-none-any.whl`（37,171バイト） | 登録、取得、オフライン導入、再利用 |
| ② D04 | Linux用wheel 3本（合計109,514,232バイト） | 既存NumPyとの組み合わせ、ライブラリと辞書の読み込み、Meiの照合 |

スマホで同じプロジェクトの別チャットを開き、通常のChatモードで①の指示文を送る。登録や取得に失敗したら、ファイル名と表示されたエラーを記録して停止する。直接添付での成功は別の試験として扱う。①に成功したら②へ進む。

<details>
<summary>① TinyTag用の指示文</summary>

```text
P2-D（D01〜D03）の実機検証です。プロジェクト登録済みの verify_offline.py、dependencies.json、TinyTagのwheel 1本をそのまま使用してください。外部通信、別コードの作成、手動インストール、有料サービスの利用は行わないでください。登録ファイルが取得できなければ、取得できなかったファイル名と原因を報告して止めてください。

書き込み可能な新しい作業フォルダを1つ作り、次の2コマンドを同じ作業フォルダで順番に実行してください。入力のパスは実際の場所に合わせてください。1回目が失敗した場合はそこで止めてください。
python -B -P verify_offline.py --config dependencies.json --group tiny --wheels tinytag-2.3.2-py3-none-any.whl
python -B -P verify_offline.py --config dependencies.json --group tiny --wheels tinytag-2.3.2-py3-none-any.whl --reuse-only

実行コマンド、終了コード、標準出力のJSON全文を p2d_tiny_log.txt にまとめてダウンロードリンクで返してください。チャットにも各回の status、source、pip_invocations、loaded、失敗工程と原因を報告してください。認証情報は含めないでください。
```

</details>

<details>
<summary>② 音声合成用の指示文</summary>

```text
P2-D（D04）の実機検証です。プロジェクト登録済みの verify_offline.py、dependencies.json、音声合成用wheel 3本をそのまま使用してください。外部通信、別コードの作成、手動インストール、有料サービスの利用は行わないでください。登録ファイルが取得できなければ、取得できなかったファイル名と原因を報告して止めてください。

書き込み可能な新しい作業フォルダを1つ作り、次の2コマンドを同じ作業フォルダで順番に実行してください。入力のパスは実際の場所に合わせてください。1回目が失敗した場合はそこで止めてください。
python -B -P verify_offline.py --config dependencies.json --group audio --wheels pyopenjtalk_plus-0.4.1.post7-cp313-cp313-manylinux_2_24_x86_64.manylinux_2_28_x86_64.whl sudachipy-0.7.0-cp310-abi3-manylinux_2_28_x86_64.whl sudachidict_core-20261015-py3-none-any.whl
python -B -P verify_offline.py --config dependencies.json --group audio --wheels pyopenjtalk_plus-0.4.1.post7-cp313-cp313-manylinux_2_24_x86_64.manylinux_2_28_x86_64.whl sudachipy-0.7.0-cp310-abi3-manylinux_2_28_x86_64.whl sudachidict_core-20261015-py3-none-any.whl --reuse-only

実行コマンド、終了コード、標準出力のJSON全文を p2d_audio_log.txt にまとめてダウンロードリンクで返してください。チャットにも各回の status、source、pip_invocations、loaded、失敗工程と原因を報告してください。認証情報は含めないでください。
```

</details>

各回のログ、操作端末、自宅PCの状態を記録する。スクリプトのSHA-256は `1e73d478518b01e5c95036a3ab0becb87d73155ec17703b8b1d4c37cf8ab9ca7`。設定はCと同一。配布ファイルは毎回設定のSHA-256と照合する。再利用時にも入力wheelは必要で、再インストールは行わない。

**D04合格。** 2026年12月13日23時24分と23時27分（日本時間）、通常のChatGPTのLinux x86_64、Python 3.13.5で実施。提供された `p2d_tiny_log.txt` と `p2d_audio_log.txt` の4件すべてが終了コード0、`status=success`、`stage=complete`、`wheels_verified=true` だった。

| 実行 | 開始前の保存先 | `source` | pip呼び出し | 所要時間 |
|---|---|---|---:|---:|
| TinyTag 初回 | 未導入 | `installed` | 1回 | 2.566秒 |
| TinyTag 再利用 | 導入済み | `reused` | 0回 | 1.180秒 |
| 音声合成用 初回 | 未導入 | `installed` | 1回 | 5.106秒 |
| 音声合成用 再利用 | 導入済み | `reused` | 0回 | 1.192秒 |

| ID | 判定 | 根拠 |
|---|---|---|
| D01 | 取得・照合に合格。別チャット条件は未確認 | プロジェクト登録ファイルを使用したとの報告。スクリプト、設定、全4本のwheelのSHA-256をCodexで再計算し、各回の報告値と一致 |
| D02 | 合格 | TinyTag 2.3.2をローカルwheelから導入し、別プロセスで読み込んだ |
| D03 | 合格 | TinyTagを同じ作業フォルダから再導入なしで読み込んだ |
| D04 | 合格 | 音声合成用3本と既存のNumPy 2.3.5が両回とも読み込めた。Open JTalk辞書の初期化、Sudachi辞書による日本語の解析、HTSEngineの呼び出し口を確認。Meiは862,503バイト、設定のSHA-256と一致 |

最初はTinyTagのwheelが見つからず、Pythonの実行前に停止したとの報告がある。登録を修正した後の4回が上表の対象。2グループは別の作業フォルダで、各グループ内の2回は同じ場所を使用した。作業フォルダの違いだけでは別チャットかどうかは分からない。端末と自宅PCの状態も未確認。オフライン導入はスクリプトの指定と実行記録から判定し、独立した通信監視はしていない。

<a id="hashes"></a>

### P2-E モデルの照合値と合格条件

[各回の指示文と実機結果](p2.md#p2-e-モデルの読み込みと再利用を確かめる)を参照。初回は23時36分58秒、別チャットは23時39分57秒に開始。スクリプト、設定、MeiのSHA-256は以下のとおり。wheel 3本はJSONの `wheels` を[設定ファイル](../../tests/p2/dependencies.json)の対応する値、または手元の原本と照合する。

```text
verify_model.py    c3f0d210e01056f392166502bd6c7935c0fc4da2e1fa04bf8285ac66347e5c9e
verify_offline.py  1e73d478518b01e5c95036a3ab0becb87d73155ec17703b8b1d4c37cf8ab9ca7
dependencies.json  55ea78747db657faacaa2574d68fa7f362ffc0c3b4824e93b7c70418f14d6ef1
Mei                f3be49a6838904a6c218790b64e07c3e83c1886e995dca284b413caab19184de
```

```powershell
Get-FileHash tests/p2/verify_model.py,tests/p2/verify_offline.py,tests/p2/dependencies.json,.p2-work/p2-d-audio/*.whl
```

**合格条件**　スクリプト、設定、配布ファイルの照合値を確認する。各回で終了コード0、`status=success`、各ケースの `stage=complete`、同じMeiのSHA-256と `sample_rate_hz=48000` が必要。48,000 Hzはモデルの設定値で、音声品質の評価は含まない。

| ID | 試す条件 | 合格条件 |
|---|---|---|
| E01 | 初回の読み込み | モデルのSHA-256が一致し、エンジンから想定した応答を得る。MeiではHTS Engineが48,000 Hzを返す |
| E02 | 同一チャット・同じ保存先でPythonを再起動 | 再導入なしで同じモデルを新しいプロセスに読み込める |
| E03 | 未使用の保存先で再実行 | 既存環境だけで動くか、登録ファイルから自動で再構築し、E01と同じ結果を得る |
| E04 | 同じプロジェクトの別チャット | 依存ファイルの再登録・再添付なしで、再利用または自動再構築によりE01を再現できる |
| E05 | 別の日に新しいチャット | スマホから自宅PC停止中に、追加料金・手動構築なしでE04を再現できる |

操作端末、自宅PCの状態、別チャットの使用は利用者の記録を確認する。別日は `timestamp_jst` で判定する。

<a id="licenses"></a>

## 取得元、費用、ライセンスの確認記録（A10）

自動導入の対象は [dependencies.json](../../tests/p2/dependencies.json) の固定版。PyPIの配布ファイル（wheel）をSHA-256で照合する。モデルはパッケージに含まれ、モデル自体も読み込み前に毎回照合する。動画を外部サービスに送る処理や有料APIへの切り替えはない。ダウンロードした実行ファイル、辞書、モデルはGit管理に含めない。

| 使用したもの | 確認した情報 |
|---|---|
| [TinyTag 2.3.2](https://pypi.org/project/tinytag/2.3.2/) | MIT。小さなライブラリの導入と読み込みを試すために使用 |
| [ffmpeg-binaries 1.1.0](https://pypi.org/project/ffmpeg-binaries/1.1.0/) | Python部分はMIT。今回のWindows版の実行ファイルにはGPL v3の文書が同梱されていた。[FFmpegの利用条件](https://ffmpeg.org/legal.html)はビルドによって異なる |
| [pyopenjtalk-plus 0.4.1.post7](https://pypi.org/project/pyopenjtalk-plus/0.4.1.post7/) | Python部分はMIT。[Open JTalk](https://open-jtalk.sourceforge.net/) と [HTS Engine](https://hts-engine.sourceforge.net/) は修正BSD。付属辞書の条件も別途確認する |
| [NumPy 2.2.6](https://numpy.org/doc/2.2/license.html)、[SudachiPy 0.7.0](https://pypi.org/project/SudachiPy/0.7.0/)、[SudachiDict-core 20261015](https://pypi.org/project/SudachiDict-core/20261015/) | NumPyはBSD 3条項、Sudachi関連はApache 2.0。再配布する場合は同梱ライブラリや辞書の個別表示も確認する |
| [HTS Voice “Mei”](https://github.com/tsukumijima/pyopenjtalk-plus/blob/master/pyopenjtalk/htsvoice/LICENSE_mei_normal.htsvoice) | MMDAgent Project Team、© 2009–2013 Nagoya Institute of Technology, Department of Computer Science。[CC BY 3.0](https://creativecommons.org/licenses/by/3.0/) の表示条件がある |

モデルと生成音声それぞれの利用条件、表示例、同期後の動画の公開に関する未確定事項は[P3の調査記録](p3.md#licenses)を参照。条件が確定するまでは公開可と判定しない。

NumPy 2.2.6はP2-A用の固定版。通常のChatGPTのD04・E01〜E04では既存の2.3.5を使用した。
