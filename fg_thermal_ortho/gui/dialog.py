# -*- coding: utf-8 -*-
import json
import os
from collections import OrderedDict
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

from qgis.core import (QgsColorRampShader, QgsProject, QgsRasterLayer, QgsRasterShader,
                       QgsSettings, QgsSingleBandPseudoColorRenderer)
from qgis.PyQt.QtCore import Qt, QUrl
from qgis.PyQt.QtGui import QColor, QDesktopServices
from qgis.PyQt.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDoubleSpinBox,
                                 QFileDialog, QFormLayout, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView,
                                 QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QProgressBar,
                                 QPushButton, QScrollArea, QSlider, QSpinBox, QSplitter, QTableWidget,
                                 QTableWidgetItem, QTabWidget, QTextBrowser, QVBoxLayout, QWidget)

from ..core import fuse, geometry, license, meta, pairing, remote, sdk, split
from .guide import HTML
from .preview import STOPS, Preview, make_preview
from .theme import QSS
from .worker import Worker

KEY = "fg_thermal_ortho/"
# 出力形式: 表示名, 並べ方, 可視光の倍率
FORMATS = {"metashape": ("Metashape用（4バンドTIFF）", "stack", 256),
           "pix4d": ("Pix4Dmapper用（4バンドTIFF）", "stack", 10),
           "odm": ("OpenDroneMap用（可視光JPG＋温度TIFF）", "odm", 1)}
SDK_URL = "https://www.dji.com/downloads/softwares/dji-thermal-sdk"
CHECKED, UNCHECKED = Qt.CheckState.Checked, Qt.CheckState.Unchecked


def pick_alignment_pairs(pairs, n=12):
    """撮影全体から均等に選ぶ"""
    if len(pairs) <= n:
        return list(pairs)
    return [pairs[round(i * (len(pairs) - 1) / (n - 1))] for i in range(n)]


class ThermalDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("FG Thermal Ortho")
        self.setStyleSheet(QSS)
        self.resize(1120, min(960, self.screen().availableGeometry().height() - 60))
        self.pairs, self.alignments, self.worker = [], {}, None
        self.settings = QgsSettings()
        self.licensed = False
        self._views = OrderedDict()                   # 一度見た重なり
        self._showing = self._shown = None            # 重なりを計算中の行、最後に表示を指示した行

        self.tabs = QTabWidget()
        area = QScrollArea()       # 小さい画面でも操作できるようにする
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setWidget(self._tab_fuse())
        self.tabs.addTab(area, "① ペア合成")
        self.tabs.addTab(self._tab_split(), "② 温度ラスタ作成")
        g = QTextBrowser()
        g.setHtml(HTML)
        self.tabs.addTab(g, "③ 使い方・ソフト別の設定")

        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.cancel_btn = self._button("中止", self.stop, "sub")
        self.cancel_btn.setEnabled(False)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(110)
        row = QHBoxLayout()
        row.addWidget(self.bar, 1)
        row.addWidget(self.cancel_btn)
        lay = QVBoxLayout(self)
        lay.addLayout(self._license_row())
        lay.addWidget(self.tabs, 1)
        lay.addLayout(row)
        lay.addWidget(self.log)
        self._update_buttons()

    # ------------------------------------------------------------ ライセンス
    def _license_row(self):
        self.lic_code = QLineEdit(self._license_cache().get("code", ""))
        self.lic_code.setPlaceholderText("FGTO-XXXX-XXXX-XXXX")
        self.lic_code.setFixedWidth(230)
        self.lic_btn = self._button("認証", self.activate_license, "sub")
        self.lic_label = self._hint("ライセンスコードを入力して「認証」を押してください。")
        h = QHBoxLayout()
        h.addWidget(QLabel("ライセンスコード"))
        h.addWidget(self.lic_code)
        h.addWidget(self.lic_btn)
        h.addWidget(self.lic_label, 1)
        return h

    def _license_cache(self):
        try:
            d = json.loads(self.settings.value(KEY + "license", "") or "{}")
        except (TypeError, ValueError):
            d = {}
        return d if isinstance(d, dict) else {}

    def refresh_license(self):
        """画面を開くたびに呼ぶ。前回の確認が新しければ通信しない"""
        cache = self._license_cache()
        code = cache.get("code", "")
        if self.worker is not None or not code:
            return
        if license.is_fresh(code, cache):
            self._set_license(True, license.describe(cache))
        else:
            self.activate_license(code)

    def activate_license(self, code=None):
        code, cache = code or self.lic_code.text(), self._license_cache()

        def done(r):
            ok, text, new = r
            self.settings.setValue(KEY + "license", json.dumps(new))
            self._set_license(ok, text)
        self.lic_label.setText("確認しています…")
        self._start(lambda w: license.verify(code, cache), done, needs_license=False)

    def _set_license(self, ok, text):
        self.licensed = ok
        self.lic_label.setText(text)
        self._update_buttons()

    # ------------------------------------------------------------ 部品
    def _button(self, text, slot, name=""):
        b = QPushButton(text)
        b.setObjectName(name)
        b.setAutoDefault(False)
        b.clicked.connect(lambda *_: slot())
        return b

    def _hint(self, text):
        w = QLabel(text)
        w.setObjectName("hint")
        w.setWordWrap(True)
        return w

    def _path_row(self, edit, slot, extra=None):
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(edit, 1)
        h.addWidget(self._button("参照", slot, "sub"))
        if extra:
            h.addWidget(extra)
        return w

    def _ask_dir(self, edit):
        start = edit.text() or self.settings.value(KEY + "dir", "")
        d = QFileDialog.getExistingDirectory(self, "フォルダを選択", start)
        if d:
            edit.setText(d)
            self.settings.setValue(KEY + "dir", d)
        return d

    # ------------------------------------------------------------ ① 画面
    def _tab_fuse(self):
        self.in_dir, self.out_dir = QLineEdit(), QLineEdit()
        self.in_dir.setPlaceholderText("可視光（_V・_W・_Z）と熱赤外（_T）のJPGが入ったフォルダ")
        self.recursive = QCheckBox("サブフォルダも含む")
        self.max_dist = QDoubleSpinBox()
        self.max_dist.setRange(0.01, 100)
        self.max_dist.setValue(1.0)
        self.max_dist.setSuffix(" m")
        self.max_dt = QDoubleSpinBox()
        self.max_dt.setRange(0, 60)
        self.max_dt.setDecimals(0)
        self.max_dt.setValue(2)
        self.max_dt.setSuffix(" 秒")

        g1 = QGroupBox("1. 写真とペアの検出")
        f = QFormLayout(g1)
        f.addRow("写真フォルダ", self._path_row(self.in_dir, self._choose_input, self.recursive))
        h = QHBoxLayout()
        h.addWidget(QLabel("位置の差"))
        h.addWidget(self.max_dist)
        h.addWidget(QLabel("以内、撮影時刻の差"))
        h.addWidget(self.max_dt)
        h.addWidget(QLabel("以内を同一箇所とみなす"))
        h.addStretch(1)
        self.find_btn = self._button("ペアを検出", self.find_pairs)
        h.addWidget(self.find_btn)
        f.addRow("ペアの条件", h)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["可視光", "状態", "位置差", "時刻差", "熱赤外"])
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        hd = self.table.horizontalHeader()
        for i in range(5):
            hd.setSectionResizeMode(i, QHeaderView.ResizeMode.ResizeToContents)
        hd.setStretchLastSection(True)
        self.table.verticalHeader().setDefaultSectionSize(24)

        g2 = QGroupBox("3. 位置合わせ")
        v = QVBoxLayout(g2)
        h = QHBoxLayout()
        self.align_btn = self._button("自動で位置合わせ", self.align)
        self.prev_btn = self._button("重なりを確認", lambda: self.preview_selected(True), "sub")
        self.save_btn = self._button("保存", self.save_alignment, "sub")
        self.load_btn = self._button("読込", self.load_alignment, "sub")
        for b in (self.align_btn, self.prev_btn, self.save_btn, self.load_btn):
            h.addWidget(b)
        h.addStretch(1)
        v.addLayout(h)
        self.align_label = self._hint("ペアを検出してから実行します。")
        self.align_label.setMinimumHeight(self.fontMetrics().lineSpacing() * 2 + 10)
        v.addWidget(self.align_label)
        self.preview = Preview()
        self.preview.step.connect(self.step_pair)
        self.table.itemSelectionChanged.connect(self._row_changed)
        v.addWidget(self.preview, 1)
        h = QHBoxLayout()
        self.back_btn = self._button("◀ 前のペア", lambda: self.step_pair(-1), "sub")
        self.next_btn = self._button("次のペア ▶", lambda: self.step_pair(1), "sub")
        self.pair_label = self._hint("")
        self.pair_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        h.addWidget(self.back_btn)
        h.addWidget(self.pair_label, 1)
        h.addWidget(self.next_btn)
        v.addLayout(h)
        h = QHBoxLayout()
        h.addWidget(QLabel("温度の濃さ"))
        sl = QSlider(Qt.Orientation.Horizontal)
        sl.setRange(0, 100)
        sl.setValue(100)
        sl.valueChanged.connect(self.preview.set_alpha)
        h.addWidget(sl, 1)
        h.addWidget(self._hint("画像上をドラッグで境目を移動"))
        v.addLayout(h)

        sp = QSplitter(Qt.Orientation.Horizontal)
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 14, 0, 0)
        lv.addWidget(self.table)
        sp.addWidget(left)
        sp.addWidget(g2)
        sp.setSizes([500, 540])

        g_t = QGroupBox("2. 温度の計算（DJI Thermal SDK）")
        gt = QGridLayout(g_t)
        self.sdk_dir = QLineEdit(self.settings.value(KEY + "sdk", ""))
        self.sdk_dir.setPlaceholderText("DJI Thermal SDKのZIPを展開したフォルダ（Windows / Linux）")
        page = self._button("入手先を開く", lambda: QDesktopServices.openUrl(QUrl(SDK_URL)), "sub")
        gt.addWidget(QLabel("SDKフォルダ"), 0, 0)
        gt.addWidget(self._path_row(self.sdk_dir, lambda: self._ask_dir(self.sdk_dir), page), 0, 1)
        self.t_cond = QComboBox()
        self.t_cond.addItem("写真に記録された条件", False)
        self.t_cond.addItem("条件を指定", True)
        self.emis, self.refl, self.tdist, self.humi = (QDoubleSpinBox() for _ in range(4))
        for w_, key, dec, step, val, suf in ((self.emis, "emissivity", 2, 0.01, 0.95, ""),
                                             (self.refl, "reflected", 1, 1, 25, " ℃"),
                                             (self.tdist, "distance", 0, 1, 5, " m"),
                                             (self.humi, "humidity", 0, 5, 50, " %")):
            w_.setRange(*sdk.RANGES[key])
            w_.setDecimals(dec)
            w_.setSingleStep(step)
            w_.setValue(val)
            w_.setSuffix(suf)
        self.tdist.setToolTip("SDKの上限は25mです。それより遠いときは25mにします。")
        h = QHBoxLayout()
        h.addWidget(self.t_cond)
        for t_, w_ in (("放射率", self.emis), ("反射温度", self.refl), ("距離", self.tdist), ("湿度", self.humi)):
            h.addWidget(QLabel(t_))
            h.addWidget(w_)
        h.addStretch(1)
        self.cmp_btn = self._button("温度を確認", self.check_temperature, "sub")
        h.addWidget(self.cmp_btn)
        gt.addWidget(QLabel("測定条件"), 1, 0)
        gt.addLayout(h, 1, 1)
        self.t_cond.currentIndexChanged.connect(lambda *_: self._cond_changed())
        self._cond_changed()

        g3 = QGroupBox("4. 合成")
        gl = QGridLayout(g3)
        self.crop = QComboBox()
        self.crop.addItem("共通範囲で切り抜く（推奨）", True)
        self.crop.addItem("可視光の全範囲を残す（マスクも出力）", False)
        self.fine = QCheckBox("1枚ごとのずれを微調整")
        self.fine.setChecked(True)
        self.compress = QCheckBox("圧縮する")
        self.compress.setChecked(True)
        self.jobs = QSpinBox()
        self.jobs.setRange(1, 8)
        self.jobs.setValue(2)
        gl.addWidget(QLabel("出力フォルダ"), 0, 0)
        gl.addWidget(self._path_row(self.out_dir, lambda: self._ask_dir(self.out_dir)), 0, 1, 1, 6)
        self.fmt = QComboBox()
        for k, f_ in FORMATS.items():
            self.fmt.addItem(f_[0], k)
        self.scale = QSpinBox()
        self.scale.setRange(1, 256)
        self.scale.setToolTip("可視光の値（0〜255）に掛ける数です。Pix4Dmapperで写真の照合に失敗するときは小さくします。")
        gl.addWidget(QLabel("出力形式"), 1, 0)
        gl.addWidget(self.fmt, 1, 1)
        gl.addWidget(QLabel("可視光の倍率"), 1, 2)
        gl.addWidget(self.scale, 1, 3)
        gl.addWidget(QLabel("範囲"), 2, 0)
        gl.addWidget(self.crop, 2, 1)
        gl.addWidget(self.fine, 2, 2)
        gl.addWidget(self.compress, 2, 3)
        gl.addWidget(QLabel("同時処理数"), 2, 4)
        gl.addWidget(self.jobs, 2, 5)
        self.run_btn = self._button("一括合成", self.run_fuse, "run")
        gl.addWidget(self.run_btn, 1, 6, 2, 1)
        self.fmt.currentIndexChanged.connect(lambda *_: self._format_changed())
        i = self.fmt.findData(self.settings.value(KEY + "format", "metashape"))
        self.fmt.setCurrentIndex(max(0, i))
        self._format_changed()
        gl.setColumnStretch(1, 1)

        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(g1)
        lay.addWidget(g_t)
        lay.addWidget(sp, 1)
        lay.addWidget(g3)
        return w

    # ------------------------------------------------------------ ② 画面
    def _tab_split(self):
        self.ortho, self.temp_out, self.rgb_out = QLineEdit(), QLineEdit(), QLineEdit()
        self.ortho.setPlaceholderText("Metashape・Pix4Dmapper・ODMで作ったオルソ画像（TIFF）")
        self.make_temp, self.make_rgb = QCheckBox("作成"), QCheckBox("作成")
        self.make_temp.setChecked(True)
        self.make_rgb.setChecked(True)
        self.band = QSpinBox()
        self.band.setRange(1, 20)
        self.band.setValue(4)
        self.gain, self.offs = QDoubleSpinBox(), QDoubleSpinBox()
        self.gain.setRange(0.1, 10)
        self.gain.setDecimals(4)
        self.gain.setSingleStep(0.01)
        self.gain.setValue(1)
        self.offs.setRange(-100, 100)
        self.offs.setDecimals(2)
        self.offs.setSuffix(" ℃")
        self.add_layers = QCheckBox("QGISに追加して、温度を色分け表示する")
        self.add_layers.setChecked(True)

        self.split_scale = QSpinBox()
        self.split_scale.setRange(0, 257)
        self.split_scale.setSpecialValueText("自動判定")
        self.split_scale.setToolTip("①で倍率を自分で決めたときだけ、同じ値を入れます。")
        g1 = QGroupBox("入力")
        f = QFormLayout(g1)
        f.addRow("オルソ画像", self._path_row(self.ortho, self._choose_ortho))
        f.addRow("温度のバンド番号", self.band)
        f.addRow("可視光の倍率", self.split_scale)
        g2 = QGroupBox("出力")
        f = QFormLayout(g2)
        f.addRow("表面温度ラスタ（℃）", self._path_row(self.temp_out, lambda: self._ask_save(self.temp_out), self.make_temp))
        f.addRow("可視光オルソ", self._path_row(self.rgb_out, lambda: self._ask_save(self.rgb_out), self.make_rgb))
        f.addRow("", self.add_layers)
        g3 = QGroupBox("補正（現地の実測温度に合わせる場合だけ）")
        v = QVBoxLayout(g3)
        h = QHBoxLayout()
        for a in (QLabel("補正後の温度 ＝ 温度 ×"), self.gain, QLabel("＋"), self.offs):
            h.addWidget(a)
        h.addStretch(1)
        v.addLayout(h)
        v.addWidget(self._hint("初期値（×1、＋0）なら補正なしです。"))
        self.split_btn = self._button("温度ラスタを作成", self.run_split, "run")
        self.stat_label = self._hint("")
        h = QHBoxLayout()
        h.addWidget(self.stat_label, 1)
        h.addWidget(self.split_btn)
        w = QWidget()
        lay = QVBoxLayout(w)
        for g in (g1, g2, g3):
            lay.addWidget(g)
        lay.addLayout(h)
        lay.addStretch(1)
        return w

    # ------------------------------------------------------------ 共通処理
    def say(self, text):
        self.log.appendPlainText(text.rstrip())

    def _update_buttons(self):
        busy = self.worker is not None
        have = bool(self.pairs)
        al = bool(self.alignments)
        for b, on in ((self.find_btn, True), (self.align_btn, have), (self.prev_btn, have and al),
                      (self.save_btn, al), (self.load_btn, have), (self.run_btn, have and al),
                      (self.split_btn, True), (self.cmp_btn, have)):
            b.setEnabled(on and not busy and self.licensed)
        # 重なりの計算中も、続けて前後へ送れるようにする（最後に選んだペアを表示する）
        i, on = self.table.currentRow(), have and al and self.licensed and (not busy or self._showing is not None)
        self.back_btn.setEnabled(on and i > 0)
        self.next_btn.setEnabled(on and i < len(self.pairs) - 1)
        self.lic_btn.setEnabled(not busy)
        self.cancel_btn.setEnabled(busy)

    def _start(self, func, done, needs_license=True):
        if self.worker is not None or (needs_license and not self.licensed):
            return
        w = Worker(func, self)
        self.worker = w
        w.progress.connect(lambda f: self.bar.setValue(int(f * 1000)))
        w.message.connect(self.say)

        def finish(ok, r):
            stopped = w.cancelled()
            w.wait()
            self.worker, showing, self._showing = None, self._showing, None
            self.bar.setValue(0)
            self._update_buttons()
            w.deleteLater()
            if showing is not None and (not ok or stopped):
                self.preview.clear("表示できませんでした。")
            if not ok:
                self.say("エラー: %s" % r)
                QMessageBox.warning(self, "FG Thermal Ortho", r)
            elif stopped:
                self.say("中止しました。")
            else:
                done(r)
                if self.table.currentRow() != self._shown:
                    self.preview_selected()       # 処理中に別のペアへ送られていた
        w.done.connect(lambda r: finish(True, r))
        w.failed.connect(lambda m: finish(False, m))
        self._update_buttons()
        self.cancel_btn.setEnabled(needs_license)     # ライセンスの確認は中止できない
        w.start()

    def stop(self):
        if self.worker is not None:
            self.worker.cancel()

    def closeEvent(self, e):
        self.stop()
        super().closeEvent(e)

    # ------------------------------------------------------------ ① 動作
    def _choose_input(self):
        d = self._ask_dir(self.in_dir)
        if d:
            self.out_dir.setText(os.path.join(d, "fused"))

    def find_pairs(self):
        d = self.in_dir.text().strip()
        if not os.path.isdir(d):
            QMessageBox.information(self, "FG Thermal Ortho", "写真フォルダを指定してください。")
            return
        if not self.out_dir.text().strip():
            self.out_dir.setText(os.path.join(d, "fused"))
        rec, dist, dt = self.recursive.isChecked(), self.max_dist.value(), self.max_dt.value()
        self._start(lambda w: pairing.find_pairs(d, rec, dist, dt, w.progress.emit, w.cancelled), self._found)

    def _found(self, r):
        self.pairs, single, errors = r
        self.alignments = {}
        self._shown = None
        self._views.clear()
        self.preview.clear("位置合わせのあと、ここに重なりを表示します")
        self.pair_label.setText("")
        self.table.setRowCount(len(self.pairs))
        for i, p in enumerate(self.pairs):
            cells = [p.visible.name, ("OK（同時撮影）" if p.one_shot else "OK") if p.ok else "要確認: " + p.note,
                     "—" if p.distance is None else "%.2f m" % p.distance,
                     "—" if p.dt is None else "%.0f 秒" % p.dt, p.thermal.name]
            for c, t in enumerate(cells):
                it = QTableWidgetItem(t)
                it.setToolTip(t)
                if c == 0:
                    it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    it.setCheckState(CHECKED if p.ok else UNCHECKED)
                if c == 1 and not p.ok:
                    it.setForeground(QColor("#e63946"))
                self.table.setItem(i, c, it)
        if self.pairs:
            self.table.selectRow(0)
        bad = sum(not p.ok for p in self.pairs)
        self.say("ペア %d組（要確認 %d組）、相手のない写真 %d枚" % (len(self.pairs), bad, len(single)))
        for n in single[:20]:
            self.say("  相手なし: " + n)
        for e in errors[:20]:
            self.say("  読込不可: " + e)
        self.align_label.setText("「自動で位置合わせ」を押すと、縮小した白黒画像をサーバーへ送って計算します（位置情報は送らず、計算後に消去）。" if self.pairs else "ペアがありません。")
        self._update_buttons()

    def _format_changed(self):
        key = self.fmt.currentData()
        _, layout, scale = FORMATS[key]
        self.scale.setValue(scale)
        self.scale.setEnabled(layout == "stack")
        self.crop.setEnabled(layout == "stack")     # ODM用は常に共通範囲で切り抜く
        if layout == "odm":
            self.crop.setCurrentIndex(0)
        self.settings.setValue(KEY + "format", key)

    def _cond_changed(self):
        for w in (self.emis, self.refl, self.tdist, self.humi):
            w.setEnabled(bool(self.t_cond.currentData()))

    def _source_or_warn(self, warn=True):
        """画面の設定から温度の求め方を作る。SDKが使えないときは理由を出して None"""
        folder = self.sdk_dir.text().strip()
        try:
            exe = sdk.find_exe(folder)
        except (meta.MetaError, OSError) as e:
            if warn:
                QMessageBox.warning(self, "FG Thermal Ortho", str(e))
            return None
        self.settings.setValue(KEY + "sdk", folder)
        p = {}
        if self.t_cond.currentData():
            p = dict(emissivity=self.emis.value(), reflected=self.refl.value(),
                     distance=self.tdist.value(), humidity=self.humi.value())
        return fuse.ThermalSource(exe, **p)

    def check_temperature(self):
        """選んだ写真の温度を、写真の条件と現在の設定でログへ出す"""
        i = self.table.currentRow()
        source = self._source_or_warn()
        if i < 0 or source is None:
            return
        photo = self.pairs[i].thermal

        def job(w):
            rows = [("写真の条件", fuse.ThermalSource(source.exe).load(photo))]
            if source.params:
                rows.append(("指定した条件", source.load(photo)))
            return meta.recorded_conditions(photo.path), rows

        def show(res):
            c, rows = res
            self.say("%s の温度" % photo.name)
            if c:
                self.say("  写真の条件: 放射率 %.2f、反射温度 %.1f℃、距離 %.0fm、湿度 %.0f%%"
                         % (c["emissivity"], c["reflected"], c["distance"], c["humidity"]))
            for name, t in rows:
                h, w = t.shape
                self.say("  %sでの温度: 最低 %.1f / 中心 %.1f / 最高 %.1f℃"
                         % (name, t.min(), t[h // 2, w // 2], t.max()))
        self._start(job, show)

    def checked_pairs(self):
        return [p for i, p in enumerate(self.pairs) if self.table.item(i, 0).checkState() == CHECKED]

    def align(self):
        pairs = self.checked_pairs()
        if not pairs:
            QMessageBox.information(self, "FG Thermal Ortho", "ペアにチェックを入れてください。")
            return
        source = self._source_or_warn()
        if source is None:
            return

        code = self._license_cache().get("code", "")

        def job(w):
            out, groups = {}, pairing.size_groups(pairs)
            client = remote.Client(code, w.cancelled)
            for gi, (key, ps) in enumerate(groups.items()):
                use = pick_alignment_pairs(ps)
                data = []
                for i, p in enumerate(use):
                    if w.cancelled():
                        return None
                    data.append(fuse.load_reduced(p, source))
                    w.progress.emit((gi + 0.3 * (i + 1) / len(use)) / len(groups))
                v, t = use[0].visible, use[0].thermal
                fv, ft = v.focal_px(), t.focal_px()
                out[key] = client.estimate(
                    data, (v.width, v.height), fv / ft if fv and ft else 0.0,
                    lambda f: w.progress.emit((gi + 0.3 + 0.7 * f) / len(groups)))
                if out[key] is None:
                    return None
            return out
        self._start(job, self._aligned)

    def _aligned(self, r):
        self.alignments = r
        self._views.clear()
        lines = []
        for k, a in r.items():
            lines.append("使用 %d組、残差 %.2f画素（熱赤外の画素）、熱赤外1画素＝可視光 %.1f画素"
                         % (a.pairs, a.rms, a.ratio))
        self.align_label.setText("\n".join(lines))
        for s in lines:
            self.say("位置合わせ: " + s)
        self._update_buttons()
        self.preview_selected()

    def _alignment_for(self, pair):
        return self.alignments.get(next(iter(pairing.size_groups([pair]))))

    def _client(self):
        """1枚ごとの微調整に使う接続。微調整しないときは None"""
        return remote.Client(self._license_cache().get("code", "")) if self.fine.isChecked() else None

    def step_pair(self, d):
        """前後のペアへ送る。一覧の選択も一緒に動く"""
        i = self.table.currentRow() + d
        if 0 <= i < len(self.pairs) and (self.back_btn if d < 0 else self.next_btn).isEnabled():
            self.table.selectRow(i)

    def _row_changed(self):
        self._update_buttons()
        if self.worker is None and self.licensed:
            self.preview_selected()

    def preview_selected(self, warn=False):
        """一覧で選んでいるペアの重なりを表示する"""
        i = self.table.currentRow()
        if i < 0 or i >= len(self.pairs) or not self.alignments:
            return
        p, self._shown = self.pairs[i], i
        self.pair_label.setText("%d / %d　%s" % (i + 1, len(self.pairs), p.visible.name))
        al = self._alignment_for(p)
        if al is None:
            self.preview.clear("このペアは画像サイズかズーム倍率が違うため、位置合わせがまだです。")
            return
        client, source = self._client(), self._source_or_warn(warn)
        if source is None:
            self.preview.clear("DJI Thermal SDKのフォルダを指定すると表示します。")
            return
        key = (p.visible.path, client is not None, tuple(sorted(source.params.items())))
        if key in self._views:                    # 一度見たペアはすぐ表示する
            self._views.move_to_end(key)
            self.preview.set_images(*self._views[key])
            return
        self.preview.clear("計算しています…")

        def show(r):
            self._views[key] = r[:2]
            if len(self._views) > 20:             # 1組で約4.5MB
                self._views.popitem(last=False)
            if self.table.currentRow() == i:
                self.preview.set_images(r[0], r[1])
            self.say("%s: 表示範囲 %.1f〜%.1f℃" % (p.visible.name, r[2], r[3]))
        self._showing = i
        self._start(lambda w: make_preview(p, al, client, source), show)

    def save_alignment(self):
        if len(self.alignments) != 1:
            QMessageBox.information(self, "FG Thermal Ortho", "画像サイズ・ズーム倍率が1種類のときだけ保存できます。")
            return
        f, _ = QFileDialog.getSaveFileName(self, "位置合わせを保存", self.settings.value(KEY + "dir", ""), "JSON (*.json)")
        if f:
            try:
                with open(f, "w", encoding="utf-8") as h:
                    h.write(next(iter(self.alignments.values())).to_json())
            except OSError as e:
                QMessageBox.warning(self, "FG Thermal Ortho", str(e))

    def load_alignment(self):
        f, _ = QFileDialog.getOpenFileName(self, "位置合わせを読込", self.settings.value(KEY + "dir", ""), "JSON (*.json)")
        if not f:
            return
        try:
            with open(f, encoding="utf-8") as h:
                al = geometry.Alignment.from_json(h.read())
        except (OSError, ValueError, KeyError, geometry.RegistrationError) as e:
            QMessageBox.warning(self, "FG Thermal Ortho", "読み込めませんでした: %s" % e)
            return
        r = {k: al for k in pairing.size_groups(self.pairs) if k[:2] == al.vsize and k[3:] == al.tsize}
        if not r:
            QMessageBox.warning(self, "FG Thermal Ortho", "画像サイズが今回の写真と違うため使えません。")
            return
        self._aligned(r)

    def run_fuse(self):
        pairs = self.checked_pairs()
        out = self.out_dir.text().strip()
        if not pairs or not out:
            QMessageBox.information(self, "FG Thermal Ortho", "ペアと出力フォルダを指定してください。")
            return
        todo = [(p, self._alignment_for(p)) for p in pairs]
        if any(a is None for _, a in todo):
            QMessageBox.information(self, "FG Thermal Ortho", "位置合わせがまだのペアがあります。もう一度「自動で位置合わせ」を実行してください。")
            return
        root = self.in_dir.text().strip()

        def target(p):
            stem = os.path.splitext(p.visible.name)[0]
            stem = stem[:-2] if stem.upper().endswith(("_V", "_W", "_Z")) else stem
            sub = os.path.relpath(os.path.dirname(p.visible.path), root)
            if layout == "odm" or sub.startswith(".."):     # ODMは1つのフォルダにまとめる
                sub = ""
            return os.path.normpath(os.path.join(out, sub, stem))
        fmt = self.fmt.currentData()
        layout, scale = FORMATS[fmt][1], self.scale.value()
        crop = self.crop.currentData()
        if len({target(p) for p in pairs}) < len(pairs):
            QMessageBox.warning(self, "FG Thermal Ortho", "同じ名前になる写真があります。フォルダごとに分けて処理してください。")
            return
        exist = sum(os.path.exists(f) for p in pairs for f in fuse.output_files(target(p), layout, crop))
        yes = QMessageBox.StandardButton.Yes
        if exist and QMessageBox.question(self, "FG Thermal Ortho", "同じ名前のファイルが%d枚あります。上書きしますか？" % exist) != yes:
            return
        comp, client = self.compress.isChecked(), self._client()
        source, jobs = self._source_or_warn(), self.jobs.value()
        if source is None:
            return

        def job(w):
            fusers, res, errs = {}, [], []
            relay = remote.Relay(client)
            for _, a in todo:
                if id(a) not in fusers:
                    fusers[id(a)] = fuse.Fuser(a, source, crop, comp, client and relay, layout, scale)

            def one(p, a):
                if w.cancelled():
                    return None
                o = target(p)
                os.makedirs(os.path.dirname(o), exist_ok=True)
                return fusers[id(a)].run(p, o)
            with ThreadPoolExecutor(jobs) as ex:
                fs = {ex.submit(one, p, a): p for p, a in todo}
                left = set(fs)
                while left:
                    relay.serve()
                    ready, left = wait(left, 0, FIRST_COMPLETED)
                    for f in ready:
                        try:
                            r = f.result()
                            if r:
                                res.append(r)
                        except Exception as e:  # noqa: BLE001 1枚の失敗で全体を止めない
                            errs.append("%s: %s" % (fs[f].visible.name, e))
                    w.progress.emit(1 - len(left) / len(todo))
            return res, errs

        def done(r):
            res, errs = r
            for e in errs:
                self.say("  失敗: " + e)
            if res:
                self.say("合成 %d枚完了（温度 %.1f〜%.1f℃）: %s" % (
                    len(res), min(x["tmin"] for x in res), max(x["tmax"] for x in res), out))
            QMessageBox.information(self, "FG Thermal Ortho", "合成 %d枚が完了しました。%s\n\n次は%sでオルソ画像を作成します。"
                                    "設定は「使い方・ソフト別の設定」タブにあります。"
                                    % (len(res), "\n失敗 %d枚（下のログを確認してください）" % len(errs) if errs else "",
                                       FORMATS[fmt][0].split("用")[0]))
        self._start(job, done)

    # ------------------------------------------------------------ ② 動作
    def _choose_ortho(self):
        f, _ = QFileDialog.getOpenFileName(self, "オルソ画像を選択", self.settings.value(KEY + "dir", ""), "TIFF (*.tif *.tiff);;すべて (*)")
        if f:
            self.ortho.setText(f)
            s = os.path.splitext(f)[0]
            self.temp_out.setText(s + "_temperature.tif")
            self.rgb_out.setText(s + "_rgb.tif")
            self.settings.setValue(KEY + "dir", os.path.dirname(f))

    def _ask_save(self, edit):
        f, _ = QFileDialog.getSaveFileName(self, "出力ファイル", edit.text(), "GeoTIFF (*.tif)")
        if f:
            edit.setText(f if f.lower().endswith((".tif", ".tiff")) else f + ".tif")

    def run_split(self):
        src = self.ortho.text().strip()
        t = self.temp_out.text().strip() if self.make_temp.isChecked() else ""
        c = self.rgb_out.text().strip() if self.make_rgb.isChecked() else ""
        if not os.path.isfile(src) or not (t or c):
            QMessageBox.information(self, "FG Thermal Ortho", "オルソ画像と出力先を指定してください。")
            return
        for p in (t, c):
            if p and any(os.path.normpath(l.source()) == os.path.normpath(p)
                         for l in QgsProject.instance().mapLayers().values()):
                QMessageBox.information(self, "FG Thermal Ortho", "出力先のファイルがQGISで開かれています。レイヤを削除するか、別の名前にしてください。\n" + p)
                return
        exist = [p for p in (t, c) if p and os.path.exists(p)]
        yes = QMessageBox.StandardButton.Yes
        if exist and QMessageBox.question(self, "FG Thermal Ortho", "上書きしますか？\n" + "\n".join(exist)) != yes:
            return
        band, gain, offs = self.band.value(), self.gain.value(), self.offs.value()
        scale = self.split_scale.value()

        def done(r):
            s = "温度: 最低 %.1f / 平均 %.1f / 最高 %.1f℃（標準偏差 %.1f）" % (r["min"], r["mean"], r["max"], r["std"])
            self.stat_label.setText(s)
            self.say("作成しました。%s、可視光の倍率 %d" % (s, r["rgb_scale"]))
            if self.add_layers.isChecked():
                for p in (c, t):
                    if p:
                        self._add_layer(p, r if p == t else None)
        self._start(lambda w: split.split(src, t, c, band, gain, offs, scale, True, w.progress.emit, w.cancelled), done)

    def _add_layer(self, path, stat):
        lay = QgsRasterLayer(path, os.path.splitext(os.path.basename(path))[0])
        if not lay.isValid():
            self.say("レイヤを追加できませんでした: " + path)
            return
        if stat:
            lo, hi = stat["p2"], max(stat["p98"], stat["p2"] + 0.1)
            ramp = QgsColorRampShader(lo, hi)
            ramp.setColorRampType(QgsColorRampShader.Type.Interpolated
                                  if hasattr(QgsColorRampShader, "Type") else QgsColorRampShader.Interpolated)
            n = len(STOPS) - 1
            ramp.setColorRampItemList([
                QgsColorRampShader.ColorRampItem(lo + (hi - lo) * i / n, QColor(*[int(v) for v in STOPS[i]]),
                                                 "%.1f ℃" % (lo + (hi - lo) * i / n)) for i in range(n + 1)])
            sh = QgsRasterShader()
            sh.setRasterShaderFunction(ramp)
            r = QgsSingleBandPseudoColorRenderer(lay.dataProvider(), 1, sh)
            r.setClassificationMin(lo)
            r.setClassificationMax(hi)
            lay.setRenderer(r)
        QgsProject.instance().addMapLayer(lay)
