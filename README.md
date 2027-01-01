# Multi-Tile Player

Windowsで複数の動画を1つのウィンドウに並べて再生するアプリです。動画フォルダーから候補をランダムに選び、ファイル名を正規表現で絞り込めます。フォルダー内の動画ファイル（`.mp4`、`.mkv`、`.avi`、`.mov`）とWindowsショートカット（`.lnk`）を候補にできます。

## 使い方

ビルド済みの `dist\MultiTilePlayer` フォルダーがある場合は、中の `MultiTilePlayer.exe` を起動します。配布や移動にはフォルダー全体を使います。

1. 画面上端にカーソルを置いて操作バーを表示し、「設定」で動画フォルダーと列数・行数を指定します。初期表示は4列×4行です。
2. 開始モードを選び、「開く」を押します。選ばれた動画は指定位置で一時停止します。「開く」のメニューから不足分の補完や全枠の開き直しも選べます。
3. 各タイルはクリックで再生・一時停止、ホイールまたはシークバーで位置を調整できます。操作バーでは全動画の再生・一時停止、秒送り・秒戻し、指定開始位置への移動を一括で行えます。

設定は `%LOCALAPPDATA%\MultiTilePlayer\settings.json` に保存されます。テストなどで保存先を分ける場合は、起動時に `--settings` でファイルを指定できます。

## ソースから起動

Windows x64 と Python 3.12 を使用します。リポジトリのルートで実行します。

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m multi_tile_player
```

## Windows x64 配布版のビルド

CPython 3.12.13 x64 と PowerShell を使用します。依存バージョンは `requirements-build.txt` で固定しています。

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --workpath build/qt MultiTilePlayer.spec
```

配布フォルダーの `_internal` に Python・Qt・FFmpeg のランタイムが入っています。再生には別途 Python や FFmpeg CLI を用意する必要はありません。「移動」でキーフレームを使った補正を行う場合は、PATH にある `ffprobe` を利用できます。

## テスト

```powershell
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.venv\Scripts\python.exe -m pytest
.venv\Scripts\python.exe -m pytest -m desktop
.venv\Scripts\python.exe -m pytest -m packaged
```

実機テストと配布版テストは Windows の対話デスクトップで実行します。自作テスト動画の生成には FFmpeg CLI を使います。配布版テストはexeをビルドしてから実行します。

[製品仕様](docs/multi-tile-player.html) · [実装・テスト計画](docs/implementation-test-plan.html)
