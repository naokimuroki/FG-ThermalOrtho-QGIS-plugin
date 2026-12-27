# -*- coding: utf-8 -*-
"""熱赤外と可視光の座標の対応（numpy のみ）

対応の係数は、サーバーで推定したもの（remote.py）か、保存した位置合わせファイルから受け取る。
"""
import json

import numpy as np


class RegistrationError(Exception):
    pass


# ---------------------------------------------------------------- 変換モデル
def _basis(u, v):
    """9係数モデルの x用・y用の列"""
    r2 = u * u + v * v
    o, z = np.ones_like(u), np.zeros_like(u)
    bx = [o, u, v, z, z, z, u * r2, u * u, u * v]
    by = [z, z, z, o, u, v, v * r2, u * v, v * v]
    return bx, by


def _apply(p, u, v):
    bx, by = _basis(u, v)
    return (sum(p[i] * bx[i] for i in range(9) if p[i] != 0.0),
            sum(p[i] * by[i] for i in range(9) if p[i] != 0.0))


def _fit(u, v, x, y, w=None, full=True):
    bx, by = _basis(u, v)
    n = 9 if full else 6
    A = np.vstack([np.stack(bx[:n], 1), np.stack(by[:n], 1)])
    b = np.concatenate([x, y])
    if w is not None:
        s = np.sqrt(np.concatenate([w, w]))
        A, b = A * s[:, None], b * s
    p = np.linalg.lstsq(A, b, rcond=None)[0]
    return np.concatenate([p, np.zeros(9 - n)])


class Alignment:
    """t2v: 熱赤外→可視光、v2t: 可視光→熱赤外（いずれも中心原点・半幅で正規化した座標）"""

    def __init__(self, t2v, tsize, vsize, rms=0.0, score=0.0, pairs=0):
        self.t2v = np.asarray(t2v, float)
        self.tsize, self.vsize = tuple(tsize), tuple(vsize)
        self.rms, self.score, self.pairs = float(rms), float(score), int(pairs)
        g = np.linspace(-1, 1, 25)
        u, v = [a.ravel() for a in np.meshgrid(g, g * tsize[1] / tsize[0])]
        x, y = _apply(self.t2v, u, v)
        self.v2t = _fit(x, y, u, v)
        uu, vv = self._invert(x, y)
        self.inverse_error = float(np.hypot(uu - u, vv - v).max() * tsize[0] / 2)

    def _invert(self, x, y):
        # 近似の逆変換を初期値に、順変換の誤差を戻して収束させる
        u, v = _apply(self.v2t, x, y)
        J = np.linalg.inv(np.array([[self.t2v[1], self.t2v[2]], [self.t2v[4], self.t2v[5]]]))
        for _ in range(12):
            ex, ey = _apply(self.t2v, u, v)
            ex, ey = ex - x, ey - y
            u = u - 0.85 * (J[0, 0] * ex + J[0, 1] * ey)
            v = v - 0.85 * (J[1, 0] * ex + J[1, 1] * ey)
        return u, v

    def thermal_to_visible(self, x, y):
        tw, th = self.tsize
        vw, vh = self.vsize
        a, b = _apply(self.t2v, (x - (tw - 1) / 2) / (tw / 2), (y - (th - 1) / 2) / (tw / 2))
        return a * vw / 2 + (vw - 1) / 2, b * vw / 2 + (vh - 1) / 2

    def visible_to_thermal(self, x, y):
        tw, th = self.tsize
        vw, vh = self.vsize
        a, b = self._invert((x - (vw - 1) / 2) / (vw / 2), (y - (vh - 1) / 2) / (vw / 2))
        return a * tw / 2 + (tw - 1) / 2, b * tw / 2 + (th - 1) / 2

    @property
    def ratio(self):
        """熱赤外1画素が可視光の何画素にあたるか"""
        return float(np.sqrt(abs(self.t2v[1] * self.t2v[5] - self.t2v[2] * self.t2v[4]))
                     * self.vsize[0] / self.tsize[0])

    def common_window(self, margin=2.0, align=16):
        """全画素に温度が入る可視光側の矩形 (x0, y0, w, h)"""
        tw, th = self.tsize
        vw, vh = self.vsize
        xs, ys = np.linspace(margin, tw - 1 - margin, 101), np.linspace(margin, th - 1 - margin, 101)
        x0 = self.thermal_to_visible(np.full(101, margin), ys)[0].max()
        x1 = self.thermal_to_visible(np.full(101, tw - 1 - margin), ys)[0].min()
        y0 = self.thermal_to_visible(xs, np.full(101, margin))[1].max()
        y1 = self.thermal_to_visible(xs, np.full(101, th - 1 - margin))[1].min()
        x0, y0 = int(np.ceil(max(0, x0))), int(np.ceil(max(0, y0)))
        x1, y1 = int(np.floor(min(vw - 1, x1))), int(np.floor(min(vh - 1, y1)))
        w, h = (x1 - x0 + 1) // align * align, (y1 - y0 + 1) // align * align
        if w < vw * 0.1 or h < vh * 0.1:
            raise RegistrationError("可視光と熱赤外の写る範囲がほとんど重なっていません。")
        return x0, y0, w, h

    def to_json(self):
        return json.dumps(dict(format="fg_thermal_alignment", version=1, t2v=self.t2v.tolist(),
                               thermal_size=self.tsize, visible_size=self.vsize, rms=self.rms,
                               score=self.score, pairs=self.pairs), indent=1)

    @classmethod
    def from_json(cls, text):
        d = json.loads(text)
        if d.get("format") != "fg_thermal_alignment":
            raise RegistrationError("位置合わせファイルではありません。")
        return cls(d["t2v"], d["thermal_size"], d["visible_size"], d["rms"], d["score"], d["pairs"])


# ---------------------------------------------------------------- 画像の補間と縮小
def _bilinear(img, x, y):
    h, w = img.shape
    ok = (x >= 0) & (y >= 0) & (x <= w - 1) & (y <= h - 1)
    xi, yi = np.clip(x, 0, w - 1.001), np.clip(y, 0, h - 1.001)
    x0, y0 = xi.astype(np.int32), yi.astype(np.int32)
    fx, fy = (xi - x0).astype(np.float32), (yi - y0).astype(np.float32)
    i = y0 * w + x0
    g = img.ravel()
    top = g[i] * (1 - fx) + g[i + 1] * fx
    bot = g[i + w] * (1 - fx) + g[i + w + 1] * fx
    return top * (1 - fy) + bot * fy, ok


def block_reduce(a, k):
    h, w = a.shape[0] // k * k, a.shape[1] // k * k
    return a[:h, :w].reshape(h // k, k, w // k, k).mean((1, 3), dtype=np.float32)
