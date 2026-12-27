# -*- coding: utf-8 -*-
import numpy as np
from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtGui import QImage, QPainter
from qgis.PyQt.QtWidgets import QSizePolicy, QWidget

from ..core import fuse, geometry, imageio

STOPS = np.array([[0, 0, 4], [66, 10, 104], [147, 38, 103], [221, 81, 58], [252, 165, 10], [252, 255, 164]], float)


def colorize(t, lo, hi):
    v = np.clip((np.nan_to_num(t, nan=lo) - lo) / max(hi - lo, 0.1), 0, 1) * (len(STOPS) - 1)
    return np.stack([np.interp(v, range(len(STOPS)), STOPS[:, i]) for i in range(3)], -1).astype(np.uint8)


def make_preview(pair, al, client, source, width=1200):
    """(可視光, 温度の疑似カラー, 下限, 上限)"""
    rgb = imageio.read_rgb(pair.visible.path)
    t = source.load(pair.thermal)
    vw, vh = al.vsize
    k = max(1, vw // width)
    y, x = np.mgrid[k // 2:vh:k, k // 2:vw:k].astype(float)
    tx, ty = al.visible_to_thermal(x, y)
    (dx, dy), _ = fuse.shift_for(pair, rgb, t, al, client)
    tx, ty = tx - dx, ty - dy
    s, ok = geometry._bilinear(t, tx, ty)
    lo, hi = np.nanpercentile(t, [2, 98])
    c = colorize(s, lo, hi)
    small = rgb[k // 2::k, k // 2::k]
    c[~ok] = small[~ok]
    return small, c, float(lo), float(hi)


class Preview(QWidget):
    """左は可視光、右は温度。境目はドラッグで動かす"""
    step = pyqtSignal(int)          # 左右の矢印キー: -1 で前、+1 で次のペア

    def __init__(self):
        super().__init__()
        self.setMinimumSize(360, 180)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.a = self.b = None
        self.alpha, self.split = 1.0, 0.5
        self.text = "位置合わせのあと、ここに重なりを表示します"
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def set_images(self, rgb, thermal):
        def q(a):
            a = np.ascontiguousarray(a)
            return QImage(a.data, a.shape[1], a.shape[0], a.shape[1] * 3, QImage.Format.Format_RGB888).copy()
        self.a, self.b = q(rgb), q(thermal)
        self.update()

    def clear(self, text):
        """前のペアの画像を残さず、文字だけを表示する"""
        self.a = self.b = None
        self.text = text
        self.update()

    def keyPressEvent(self, e):
        d = {Qt.Key.Key_Left: -1, Qt.Key.Key_Right: 1}.get(e.key())
        if d:
            self.step.emit(d)
        else:
            super().keyPressEvent(e)

    def set_alpha(self, v):
        self.alpha = v / 100.0
        self.update()

    def mouseMoveEvent(self, e):
        pos = e.position().x() if hasattr(e, "position") else e.x()
        self.split = min(1.0, max(0.0, pos / max(1, self.width())))
        self.update()

    mousePressEvent = mouseMoveEvent

    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), Qt.GlobalColor.white)
        if self.a is None:
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self.text)
            return
        s = self.a.size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
        x0, y0 = (self.width() - s.width()) // 2, (self.height() - s.height()) // 2
        mode, tr = Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation
        p.drawImage(x0, y0, self.a.scaled(s, mode, tr))
        cut = int(self.split * self.width())
        p.setClipRect(cut, 0, self.width() - cut, self.height())
        p.setOpacity(self.alpha)
        p.drawImage(x0, y0, self.b.scaled(s, mode, tr))
        p.setClipping(False)
        p.setOpacity(1.0)
        p.setPen(Qt.GlobalColor.white)
        p.drawLine(cut, y0, cut, y0 + s.height())
