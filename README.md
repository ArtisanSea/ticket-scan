# きっぷスキャン画像の自動分割ツール

スキャナーで一度に読み込んだ複数のきっぷを見つけ、傾きを補正して1枚ずつ保存するPythonツールです。PNGを標準形式として保存し、元画像を縮小せず、DPI（印刷・スキャン解像度の情報）も引き継ぎます。

## 1. はじめに

### ターミナルを開く

1. キーボードの `command (⌘) + space` を押してSpotlight検索を開きます。
2. `ターミナル` または `Terminal` と入力し、表示されたアプリを開きます。
3. Finderでこのツールのフォルダを見つけます。ターミナルに `cd ` と入力し（最後に半角スペースを入れます）、Finderからフォルダをターミナルの画面へドラッグ＆ドロップします。
4. `return` キーを押すと、そのフォルダへ移動します。入力したコマンドは `cd /.../ticket-scan` のようになります。

### Pythonが使えるか確認する

ターミナルで次を実行します。

```bash
python3 --version
```

`Python 3.10` 以上と表示されれば使えます。コマンドが見つからない場合やバージョンが古い場合は、[python.org の macOS向けダウンロードページ](https://www.python.org/downloads/macos/)から新しいPython 3をインストールし、ターミナルを開き直して再確認してください。Pythonと、このツールに必要なライブラリは無料で利用できます。

## 2. 初回セットアップ

ターミナルでツールのフォルダに移動してから、次のコマンドを**上から順番に**実行してください。

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

仮想環境（`.venv`）を使うと、このツール用のライブラリをほかのPython作業と分けて管理できます。`source` の行は、ターミナルを開くたびに実行して仮想環境を有効にする必要があります。有効になると、入力欄の先頭に `(.venv)` と表示されます。

## 3. きっぷを切り抜く

1. スキャン画像を `input` フォルダに入れます。PNG、TIFF、JPEGに対応しています。
2. ターミナルを開いてツールのフォルダへ移動し、仮想環境を有効にします。

   ```bash
   cd /ここに/ticket-scanのフォルダのパス
   source .venv/bin/activate
   ```

   `cd` の後ろは、ご自身のフォルダの場所に置き換えてください。Finderからフォルダをターミナルへドラッグ＆ドロップすると、場所を入力できます。

3. まず `--debug` を付けて枠の認識具合を確認します。

   ```bash
   python crop_tickets.py -i input -o output --debug
   ```

   `output` フォルダに切り抜き画像と `debug_元画像名.jpg` が作られます。デバッグ画像の赤い枠がきっぷを囲んでいること、番号が上から下・左から右の順になっていることを確認してください。問題がなければ、通常は次のコマンドで実行します。

   ```bash
   python crop_tickets.py -i input -o output
   ```

画像を1枚だけ処理する場合は、入力ファイルのパスを指定します。

```bash
python crop_tickets.py -i input/scan.png -o output
```

出力ファイル名は `元画像名_連番3桁.png` です（例：`scan_001.png`）。同じ出力先にある同名ファイルは上書きされるため、必要な画像は別の場所へ移動してから再実行してください。

## 4. 設定を変える

```bash
python crop_tickets.py -i input -o output --bg black --dpi 600 --padding 15 --format png
```

| オプション | 初期値 | 説明 |
| --- | --- | --- |
| `-i`, `--input` | 必須 | 画像ファイル、または画像を入れたフォルダ |
| `-o`, `--output` | `./output` | 切り抜き画像の保存先 |
| `-b`, `--bg` | `black` | スキャン時の背景。黒い紙を敷いた場合は`black`、白い背景の場合は`white` |
| `-d`, `--dpi` | `600` | スキャン解像度。サイズ判定に使います |
| `-p`, `--padding` | `15` | 切り抜きの周囲に残す余白（ピクセル） |
| `-f`, `--format` | `png` | 保存形式。`png`、`tiff`、`jpg`から選択 |
| `--min-mm` | `20` | 検出する領域の短い辺の最小長さ（mm） |
| `--max-mm` | `160` | 検出する領域の長い辺の最大長さ（mm） |
| `-t`, `--threshold` | 自動 | 二値化の閾値。0～255の数値を指定 |
| `--debug` | なし | 検出枠と番号を描いた確認画像も保存 |

PNGとTIFFは可逆形式（保存による画質劣化がない形式）です。JPEGは高画質設定で保存されますが、JPEGの性質上わずかな画質変化があります。元画像は切り抜きのために縮小せず、DPI情報も引き継ぎます。

## 5. うまく切り抜けないとき

**きっぷが見つからない**

- 黒い背景は、白いきっぷの輪郭が見えやすくなるためおすすめです。
- 白い背景でスキャンした場合は、`--bg white` を試してください。

  ```bash
  python crop_tickets.py -i input -o output --bg white --debug
  ```

- `debug_元画像名.jpg` を見ながら、閾値を変えて試します。

  ```bash
  python crop_tickets.py -i input -o output --threshold 100 --debug
  ```

  `100` は例です。認識しやすくなる値は画像によって異なります。閾値を指定しない場合は自動で決めます。

**ホコリや小さなゴミまで切り抜かれる**

最小サイズを大きくして、短い辺が指定した長さより小さい領域を除外します。

```bash
python crop_tickets.py -i input -o output --min-mm 25 --debug
```

**きっぷの端が切れている**

余白を増やして再実行します。

```bash
python crop_tickets.py -i input -o output --padding 30
```

**何も保存されない／結果が不自然**

- 指定した入力パスと、`input` フォルダ内の画像形式（PNG、TIFF、JPEG）を確認します。
- `--dpi` が実際のスキャン設定と合っているか確認してください。サイズによる検出判定が変わります。
- `--debug` 画像で検出枠を確認し、`--bg` や `--threshold` を調整します。

処理中に画像以外のファイルは無視されます。検出できなかった画像がある場合は、ターミナルにも調整方法の案内が表示されます。

## 6. 終了するとき

仮想環境を終了するには、次を実行します。

```bash
deactivate
```

次回からは「ターミナルを開く → ツールのフォルダへ移動 → `source .venv/bin/activate` → 実行」の順で使えます。
