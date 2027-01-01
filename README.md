# Multi-Tile Player

Windows 上で複数の動画をひとつのウィンドウに並べるツールです。フォルダーから動画をランダムに選び、必要に応じてファイル名を正規表現で絞り込めます。

## Qt版の起動と設定

Windows x64 と Python 3.12 を使用します。リポジトリのルートで実行してください。

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m multi_tile_player
```

初回は空の4列×4行を表示します。「設定」で変更した有効な値は、`%LOCALAPPDATA%\MultiTilePlayer\settings.json` に保存されます。旧版の設定を使う場合は、旧版の作業フォルダーから起動するか、`--legacy-settings` で旧 `config.json` を指定します。移行は Qt 版の保存先にまだファイルがないときに行います。試験などで保存先を分ける場合は `--settings` を指定してください。この指定で旧設定も移行するときは `--legacy-settings` を併用します。

テスト環境は `requirements-dev.txt` でセットアップします。`python -m pytest` は設定とQMLの回帰テスト、`python -m pytest -m desktop` は Windows の対話デスクトップでの起動テストを実行します。QMLの `objectName` は操作の役割を表す固定名、タイルは左上からの行順で `tile_0` から付けます。アイコンを使うボタンには、操作名の `Accessible.name` を指定します。

## Windows x64 配布フォルダーのビルド

Windows x64、CPython 3.12.13 x64、および PowerShell を使います。以下の `python` にはその CPython を指定してください。リポジトリのルートで、PyInstaller 6.16.0 とフック 2025.9 を使ってビルドします。PyInstaller のフォルダー構成は既存の Windows ビルドと同じツールで生成でき、Nuitka 向けの C コンパイラー環境の追加が不要です。

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --workpath build/qt MultiTilePlayer.spec
Get-FileHash dist\MultiTilePlayer\MultiTilePlayer.exe -Algorithm SHA256
```

`dist\MultiTilePlayer` フォルダー全体が配布物です。`MultiTilePlayer.exe` を起動します。同じフォルダーに付属する `_internal` には Python ランタイム、Qt DLL、QML、Windows プラットフォームとマルチメディアのプラグイン、FFmpeg DLL が入ります。設定は通常どおりユーザーごとの保存先を使います。実行環境には Python や FFmpeg CLI のインストールは不要です。

配布形を検証するときは、ビルド後に同じ仮想環境へ `requirements-dev.txt` を追加し、Windows の対話デスクトップで `.venv\Scripts\python.exe -m pytest -m packaged` を実行します。検証時は自作動画を生成するために FFmpeg CLI を使います。

## 旧版のセットアップ

1. Windows に Python（Tkinter 付き）と MPC-BE x64 をインストールします。MPC-BE の実行ファイルが `C:\Program Files\MPC-BE x64\mpc-be64.exe` 以外にある場合は、`video_play.py` の `MPC_BE_PATH` を変更してください。
2. ランダムな位置から再生するには、FFmpeg に含まれる `ffprobe` を `PATH` に追加します。
3. リポジトリのフォルダーで次のコマンドを実行します。

   ```powershell
   python -m pip install psutil pywin32
   python video_play.py
   ```

## 旧版の使い方

動画フォルダー、画面の解像度、列数と行数を指定し、「実行 (Launch)」をクリックします。対応する拡張子は `.mp4`、`.mkv`、`.avi`、`.mov`、`.lnk` です。

「全て再生/一時停止」と「全て終了 (Clean)」は、このツールで起動したものを含む、実行中のすべての MPC-BE インスタンスに作用します。「全て終了 (Clean)」を実行すると、タスクバーの自動非表示も解除されます。
