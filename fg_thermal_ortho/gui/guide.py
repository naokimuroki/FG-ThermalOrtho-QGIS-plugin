# -*- coding: utf-8 -*-
HTML = """
<h3>ライセンスコード</h3>
<p>画面上部に発行されたコードを入れて「認証」を押すと、①と②が使えます。1日1回、画面を開いたときにインターネットで確認します。
通信できない場所でも、前回の確認から14日間は使えます。</p>
<h3>インターネットを使う処理</h3>
<p>「自動で位置合わせ」と「1枚ごとのずれを微調整」は、<b>forestgeo.info のサーバーで計算します</b>。
送るのは、縮小した白黒の可視光画像と、明暗だけに直した熱赤外画像です。撮影位置・撮影日時・ファイル名・温度の値は送りません。
画像は計算が終わると消えます。発注者のデータなど、外部への送信に了解が要る写真では、先に確認してください。</p>
<p>通信できない場所では、保存した位置合わせを「読込」し、微調整をオフにすれば合成できます。② はインターネットなしで動きます。</p>
<h3>近くから撮るときの注意</h3>
<p>2台のカメラは少し離れて付いているため、近くの物ほど2枚のずれ方が変わります。
対象までの距離が10mより近いときは、<b>距離をそろえて</b>撮ってください。距離が大きく違う写真は、チェックを分けて別々に位置合わせします。</p>
<h3>全体の流れ</h3>
<ol>
<li><b>①ペア合成</b>で、使うソフトに合わせた「出力形式」を選んで合成する</li>
<li>Metashape・Pix4Dmapper・OpenDroneMapのどれかで、オルソ画像を作る</li>
<li><b>②温度ラスタ作成</b>で、表面温度（℃）のラスタと可視光オルソを書き出す</li>
</ol>
<p>どのソフトでも、合成した画像だけを使い、元のJPGは混ぜないでください。
オルソ画像ができたら、温度が分かっている数点で値を確かめてください。</p>
<h3>重なりの確認</h3>
<p>位置合わせのあと、「前のペア」「次のペア」、左右の矢印キー、一覧のクリックで、ペアを順に確認できます。
合っていないペアは、一覧のチェックを外すと合成されません。</p>
<h3>ペアの「OK（同時撮影）」</h3>
<p>衛星の受信が不安定な場所では、同時に撮った2枚でも記録位置が離れることがあります。
撮影時刻・連番・カメラの向きがそろっていれば、位置の差が条件を超えていても同じ撮影とみなします。</p>
<h3>Metashape（Professional版 2.3で確認）</h3>
<p>上から順に作業します。英語のあとの（ ）は日本語表示での名前です。</p>
<table border="1" cellspacing="0" cellpadding="5">
<tr><th align="left">作業（メニュー）</th><th align="left">画面の項目</th><th align="left">設定</th></tr>
<tr><td>1. 写真のアライメント<br>Workflow &gt; Align Photos<br>（ワークフロー &gt; 写真のアライメント）</td>
<td>すべて</td><td>通常どおり</td></tr>
<tr><td>2. 形状の作成<br>Workflow &gt; Build Model または Build DEM<br>（モデル構築 または DEM構築）</td>
<td>すべて</td><td>通常どおり</td></tr>
<tr><td rowspan="4">3. オルソ画像の作成<br>Workflow &gt; Build Orthomosaic<br>（ワークフロー &gt; オルソモザイク構築）</td>
<td>Blending mode（ブレンドモード）</td><td>Mosaic（モザイク）。初期値のまま</td></tr>
<tr><td>Color source（カラーソース）</td><td>Images（画像）。初期値のまま</td></tr>
<tr><td>Automatic color enhancement（自動色補正）</td><td><b>オフ</b>。温度の値が変わるため</td></tr>
<tr><td>Enable hole filling（穴埋めを有効にする）</td><td>どちらでも可。オンでは、写っていない穴が推定値で埋まる</td></tr>
<tr><td rowspan="3">4. オルソ画像の書き出し<br>Export Orthomosaic – TIFF<br>（オルソモザイクをエクスポート – TIFF）</td>
<td>Raster transform（ラスター変換）</td><td><b>None（無し）</b></td></tr>
<tr><td>TIFF compression（TIFF圧縮）</td><td>LZW。<b>JPEGは使わない</b></td></tr>
<tr><td>Save alpha channel（アルファチャンネルを書き込む）</td><td><b>オン</b></td></tr>
<tr><td>使わない機能<br>Tools &gt; Calibrate Colors<br>（ツールメニュー内の色の補正）</td>
<td>−</td><td><b>実行しない</b>。1〜4の画面には出てこない、独立した機能</td></tr>
</table>
<p>「可視光の全範囲を残す」で合成した場合は、3の<b>直前</b>に File &gt; Import &gt; Import Masks で、
同じフォルダの <code>{filename}_mask.png</code> を読み込みます。温度のない周縁部が混ざるのを防ぐためです。</p>
<h3>Pix4Dmapper</h3>
<table border="1" cellspacing="0" cellpadding="5">
<tr><td>カメラモデル</td><td>Image Properties Editor でカメラを編集し、4バンドにする。重みは
赤0.2126、緑0.7152、青0.0722、<b>温度0</b>（温度を写真の照合に使わない）</td></tr>
<tr><td>明るさ・色の補正</td><td>選べるものはすべて<b>なし</b>にする</td></tr>
<tr><td>出力</td><td>オルソモザイクを GeoTIFF で書き出す</td></tr>
</table>
<p>照合に失敗するときは、①の「可視光の倍率」を変えて合成し直します。</p>
<h3>OpenDroneMap（ODM / WebODM）</h3>
<p>出力フォルダの <code>_RGB.jpg</code> と <code>_LWIR.tif</code> を<b>すべて一緒に</b>1つのプロジェクトへ入れ、
次のオプションを付けて処理します。</p>
<table border="1" cellspacing="0" cellpadding="5">
<tr><td><code>--skip-band-alignment</code></td><td>位置は合わせ済みなので、ODM側の位置合わせを省く</td></tr>
<tr><td><code>--texturing-skip-global-seam-leveling</code></td><td>写真ごとの明るさ補正で温度が変わるのを防ぐ</td></tr>
<tr><td><code>--radiometric-calibration</code></td><td><b>none のまま</b>（初期値）</td></tr>
</table>
<p>できた <code>odm_orthophoto/odm_orthophoto.tif</code>（赤・緑・青・LWIR・アルファの5バンド）を②で開きます。
ODMのオルソ画像は真上から見た投影だけなので、急な擁壁の正面図にはMetashapeなどを使います。</p>
<h3>合成画像の値</h3>
<table border="1" cellspacing="0" cellpadding="5">
<tr><td>可視光</td><td>4バンドTIFFでは R・G・B（0〜255）× 倍率（Metashape用256、Pix4Dmapper用10）</td></tr>
<tr><td>温度</td><td>（温度℃ ＋ 100）× 100。0は温度なし</td></tr>
</table>
<h3>DJI Thermal SDKの準備（最初の1回）</h3>
<ol>
<li>「2. 温度の計算」の「入手先を開く」から、DJI Thermal SDK（Windows版またはLinux版）をダウンロードする</li>
<li>同梱の License.txt を確認し、ZIPを展開する</li>
<li>展開したフォルダを「SDKフォルダ」に指定する</li>
</ol>
<p>SDKはこのプラグインに含まれていません。
SDKにMac用はありませんが、合成後のTIFFがあれば、Metashapeと②はMacでも使えます。</p>
<h3>温度の値について</h3>
<ul>
<li>写っている物の<b>表面温度</b>です。草木の茂った場所は、地面ではなく葉や枝の温度になります。</li>
<li>Mavic 3Tは撮影時に放射率などを変えられません。写真に入っている条件が当日と違うときは、
「条件を指定」で値を入れます。条件は<b>合成の前に</b>決めてください。後から変えると合成とオルソ化のやり直しになります。</li>
<li>放射率の目安: コンクリート・アスファルト・植生は0.93〜0.98。金属は低く、正確に測れません。</li>
<li>反射温度は、開けた屋外では気温より低くなることがあります。</li>
<li>現地で測った温度があれば、②の「補正」で倍率と加算値を入れて合わせられます。</li>
</ul>
"""
