# Multi-Tile Player

Windows 上で複数の MPC-BE ウィンドウを起動し、指定した行数と列数で画面に並べるツールです。フォルダーから動画をランダムに選び、必要に応じてファイル名を正規表現で絞り込めます。

## セットアップ

1. Windows に Python（Tkinter 付き）と MPC-BE x64 をインストールします。MPC-BE の実行ファイルが `C:\Program Files\MPC-BE x64\mpc-be64.exe` 以外にある場合は、`video_play.py` の `MPC_BE_PATH` を変更してください。
2. ランダムな位置から再生するには、FFmpeg に含まれる `ffprobe` を `PATH` に追加します。
3. リポジトリのフォルダーで次のコマンドを実行します。

   ```powershell
   python -m pip install psutil pywin32
   python video_play.py
   ```

## 使い方

動画フォルダー、画面の解像度、列数と行数を指定し、「実行 (Launch)」をクリックします。対応する拡張子は `.mp4`、`.mkv`、`.avi`、`.mov`、`.lnk` です。

「全て再生/一時停止」と「全て終了 (Clean)」は、このツールで起動したものを含む、実行中のすべての MPC-BE インスタンスに作用します。「全て終了 (Clean)」を実行すると、タスクバーの自動非表示も解除されます。
