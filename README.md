# FG Thermal Ortho

![QGIS 3.28以降](https://img.shields.io/badge/QGIS-3.28%2B-589632)
![License: GPL v2+](https://img.shields.io/badge/License-GPL%20v2%2B-blue)

ドローンの可視光写真と熱赤外写真を1枚に合成し、**表面温度（℃）のオルソ画像**を作るQGISプラグインです。

![可視光オルソと表面温度オルソ](docs/images/result.jpg)

*斜面の漏水を調べるイメージです。上が可視光、下が表面温度で、同じ位置に重なります。施設の特定を防ぐため、架空の画像としております。*

> **English summary:** FG Thermal Ortho is a QGIS plugin that pairs and aligns DJI visible and thermal (R-JPEG) photos, writes fused 4-band images for photogrammetry software such as Agisoft Metashape, and converts the resulting orthophoto into a surface temperature raster in °C. Image alignment runs on the forestgeo.info server; only downscaled grayscale images are sent and they are deleted after processing. It requires the DJI Thermal SDK (not included) and a license code. The user interface is in Japanese.

## 特長

熱赤外写真は輪郭がぼやけやすく、それだけではオルソ化ソフトで写真どうしをつなげにくいことがあります。このプラグインは、輪郭のはっきりした可視光写真に温度を4つ目のバンドとして加えます。写真は可視光を手がかりにつながり、温度も一緒にオルソ画像になります。

- **横向き・斜めの写真に対応:** 擁壁、のり面、建物の壁の正面オルソにも使えます（Metashapeを使う場合）
- **ペアを自動で判定:** 位置、時刻、カメラの向き、ファイルの連番から、同時に撮った2枚を組にします
- **位置合わせを自動化:** 2台のカメラの画角、レンズのゆがみ、傾きの違いを、写真の輪郭から補正します
- **温度は公式の計算:** DJI Thermal SDKを使い、放射率、反射温度、距離、湿度を指定できます
- **2時期の比較ができる:** 温度が座標を持つラスタになるので、引き算だけで変化が分かります

![1枚の写真に入る情報](docs/images/fused_pair.jpg)

## 2時期の温度変化を計算できる

オルソ画像にそろえると、場所ごとの温度を**ラスタ計算**で扱えます。同じ場所を2回撮り、QGISの「ラスタ計算機」で引き算すれば、変化した所だけが浮かび上がります。

![2時期の表面温度と差分](docs/images/change.jpg)

*対策後に温度が上がった所（赤）は漏水が減り、下がった所（青）は漏水が広がったと読むイメージです。架空の画像です。*

比べるときは、2回とも同じ座標系・解像度・範囲で書き出し、季節、天気、時間帯、測定条件をできるだけそろえてください。気温の違いによる全体の差は、変化がないはずの場所の値を引いて補正できます。

## 処理の流れ

```mermaid
flowchart LR
    A["可視光写真<br>熱赤外写真"] --> B["① ペア合成<br>(このプラグイン)"]
    B -->|4バンド画像| C["オルソ化<br>(Metashapeなど)"]
    C -->|オルソ画像| D["② 温度ラスタ作成<br>(このプラグイン)"]
    D --> E["表面温度ラスタ (℃)<br>可視光オルソ"]
```

## 必要なもの

| 項目 | 内容 |
|---|---|
| 写真 | DJI機の可視光写真（`_V`、`_W`、`_Z`）と熱赤外写真（`_T`）。熱赤外は、温度データを含むR-JPEG |
| QGIS | 3.28以降。① はWindowsまたはLinux、② はMacでも可 |
| DJI Thermal SDK | [DJIの配布ページ](https://www.dji.com/downloads/softwares/dji-thermal-sdk)から各自で入手。このプラグインには**含まれていません** |
| オルソ化ソフト | Agisoft Metashape Professional、Pix4Dmapper、OpenDroneMapのどれか |
| ライセンスコード | [forestgeo.info](https://forestgeo.info/) が発行するもの |
| インターネット接続 | 位置合わせとライセンスの確認に使用 |

## インストール

1. [Releases](https://github.com/naokimuroki/fg_thermal_ortho/releases) から `fg_thermal_ortho.zip` をダウンロードします。緑の「Code」ボタンから得られるZIPは、そのままではインストールできません。
2. QGISの「プラグイン」→「プラグインの管理とインストール」→「ZIPからインストール」で、そのZIPを選びます。
3. DJI Thermal SDKをダウンロードし、同梱の `License.txt` を確認してから展開します。
4. プラグインを開き、画面上部にライセンスコードを入れて「認証」を押します。

### サーバーへ送るデータ

| 処理 | 送るもの |
|---|---|
| ライセンスの確認（1日1回） | ライセンスコード、プラグイン名 |
| 自動で位置合わせ、1枚ごとの微調整 | 上記と、縮小した白黒の可視光画像、明暗だけに直した熱赤外画像、画像の大きさ |

撮影位置、撮影日時、ファイル名、温度の値は送りません。画像は `forestgeo.info` で計算が終わると消去します。途中で切れた分は、1時間以上たってから、次に位置合わせが使われたときに消去します。発注者のデータなど、外部への送信に了解が要る写真では、先に確認してください。

通信できない場所でも、ライセンスは前回の確認から14日間有効です。保存しておいた位置合わせを読み込み、微調整をオフにすれば合成できます。温度の計算、合成、温度ラスタの作成は、すべて自分のパソコンの中で行います。

## 使い方

![① ペア合成の画面](docs/images/screen.png)

### ① ペア合成

1. **写真フォルダ**を指定し、「ペアを検出」を押します。
2. **SDKフォルダ**に、DJI Thermal SDKを展開した場所を指定します。
3. **測定条件**を決めます。「温度を確認」で、選んだ写真の温度を見られます。
4. 「**自動で位置合わせ**」を押し（1分ほど）、輪郭が合っているかを見ます。「前のペア」「次のペア」、左右の矢印キー、一覧のクリックで、ほかのペアへ順に送れます。合っていないペアは、一覧のチェックを外すと合成されません。
5. **出力形式**でオルソ化に使うソフトを選び、「一括合成」を押します。

### オルソ化（Metashapeの場合）

合成した画像**だけ**を読み込みます。元のJPGは混ぜないでください。

| 作業 | 項目 | 設定 |
|---|---|---|
| 1. Align Photos（写真のアライメント） | すべて | 通常どおり |
| 2. Build Model（モデル構築）か Build DEM（DEM構築） | すべて | 通常どおり |
| 3. Build Orthomosaic（オルソモザイク構築） | Blending mode（ブレンドモード） | Mosaic（モザイク） |
| | Automatic color enhancement（自動色補正） | **オフ** |
| 4. Export Orthomosaic（オルソモザイクをエクスポート） | Raster transform（ラスター変換） | **None（無し）** |
| | TIFF compression（TIFF圧縮） | LZW（JPEGは使わない） |
| | Save alpha channel（アルファチャンネルを書き込む） | **オン** |

ツールメニューの Calibrate Colors は、温度の値が変わるので実行しないでください。Pix4DmapperとOpenDroneMapの設定は、プラグインの「使い方・ソフト別の設定」タブにあります。

### ② 温度ラスタ作成

書き出したオルソ画像を指定し、「温度ラスタを作成」を押します。現地で測った温度があれば、倍率と加算値で補正できます。

## 温度を読むときの注意

- 値は物の**表面温度**です。草木が茂った場所では、地面ではなく葉や枝の温度になります。
- 金属、ガラス、水面、濡れた面は、周囲の熱を反射するため誤差が出やすくなります。
- 対象までの距離が10mより近いときは、**距離をそろえて**撮ってください。2台のカメラが少し離れているため、近いほどずれ方が変わります。
- 測定条件は**合成の前に**決めます。後から変えると、合成とオルソ化のやり直しになります。
- 0.01℃刻みで記録しますが、これは測定の精度ではありません。精度が必要な調査では、現地で数点の温度を測り、結果と比べてください。
- 温度差は、漏水や空洞を探す手がかりになりますが、それだけで有無を断定できるものではありません。

## 動作確認の状況

| 内容 | 状況 |
|---|---|
| 位置合わせの精度 | 正解の分かる架空の写真12組で、平均の誤差は熱赤外の0.1画素。DJI Mavic 3Tの実写11組では、サーバー化前の版との差が平均0.2画素 |
| DJI H30T（Matrice 350 RTK）+ Metashape | サーバー化前の版で、25組の合成から温度ラスタの作成まで確認。3.0では未確認 |
| DJI Mavic 3T + Metashape Professional 2.3.2 | サーバー化前の版で、55組から4バンドのオルソ画像の作成まで確認。3.0では未確認 |
| Pix4Dmapper、OpenDroneMap | 出力機能はあるが、実際のソフトでは未確認 |
| 温度の絶対値 | 現地の実測値との比較は未実施 |

不具合や、他の機種での結果は [Issues](https://github.com/naokimuroki/fg_thermal_ortho/issues) へお寄せください。写真を添付するときは、撮影位置などの情報が含まれることにご注意ください。

<details>
<summary><b>技術情報（出力形式と位置合わせの方法）</b></summary>

### 出力形式

| 形式 | ファイル | 可視光 | 温度 |
|---|---|---|---|
| Metashape用 | 4バンド UInt16 TIFF | バンド1〜3、×256 | バンド4 |
| Pix4Dmapper用 | 4バンド UInt16 TIFF | バンド1〜3、×10（変更可） | バンド4 |
| OpenDroneMap用 | `_RGB.jpg` と `_LWIR.tif` | 8bit JPEG | 1バンド UInt16 TIFF |

温度の値は `（温度℃ + 100）× 100` で、`0` は温度なしです。

### 位置合わせ

2台のカメラは機体に固定されているため、最大12組の写真から、平行移動、回転、倍率、レンズのゆがみ、傾きを表す9個の係数を1組だけ推定します。その後、1枚ごとに残った小さなずれを微調整します。

推定の計算は `forestgeo.info` のサーバーで行い、そのプログラムはこのリポジトリに含みません。プラグインが受け取るのは係数だけです。係数を使って画像を重ねる処理は、`core/geometry.py` と `core/fuse.py` にあります。

### フォルダ構成

```
fg_thermal_ortho/   プラグイン本体
  core/             写真の読み取り、ペア判定、サーバーとの通信、合成、温度ラスタ
  gui/              画面
docs/images/        このREADMEの画像
```

配布用ZIPの作り方:

```
git archive --format=zip -o fg_thermal_ortho.zip HEAD fg_thermal_ortho
```

</details>

## ライセンス

プラグインのソースコードは [GNU GPL v2](LICENSE) またはそれ以降のバージョンで公開しています。位置合わせサーバーのプログラムは公開していません。DJI Thermal SDKにはDJIの規約が適用されます。このプラグインは、利用者が用意したSDKの `dji_irp` を別のプログラムとして起動するだけで、SDKを含みません。

DJI、Agisoft Metashape、Pix4Dmapper、OpenDroneMapの名称は、各権利者のものです。本プラグインは、これらの会社や団体が提供・承認するものではありません。

## 作者

室木 直樹（Naoki Muroki） / [Forestgeo.info](https://forestgeo.info/)
