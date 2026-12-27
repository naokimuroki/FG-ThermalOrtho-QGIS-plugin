# -*- coding: utf-8 -*-
"""位置を合わせた可視光と温度を書き出す

stack: 4バンド16bit TIFF。バンド1〜3 = 可視光(0〜255) x 倍率、バンド4 = 温度
odm  : 同じ大きさの「名前_RGB.jpg」と「名前_LWIR.tif」（1バンド16bit、温度）
温度の値は (温度[℃] + 100) x 100 を四捨五入した整数。0 は「温度なし」
"""
import os
import uuid

import numpy as np

from . import geometry, imageio, meta, sdk

RGB_SCALE = 256
T_SCALE, T_OFFSET = 0.01, -100.0
REDUCE = 4
ROWS = 64


def encode_temperature(t):
    d = np.rint((t - T_OFFSET) / T_SCALE)
    return np.where(np.isfinite(d), np.clip(d, 1, 65534), 0).astype(np.uint16)


def output_files(stem, layout, crop=True):
    if layout == "odm":
        return [stem + "_RGB.jpg", stem + "_LWIR.tif"]
    return [stem + ".tif"] + ([] if crop else [stem + "_mask.png"])


class ThermalSource:
    """DJI Thermal SDK で温度を求める。params を省いた項目は、SDKが写真の値を使う"""

    def __init__(self, exe, **params):
        self.exe, self.params = exe, params

    def load(self, photo):
        return sdk.measure(self.exe, photo.path, self.params)


def load_reduced(pair, source):
    """位置合わせ用の縮小輝度と温度"""
    gray = imageio.to_gray(imageio.read_rgb(pair.visible.path))
    return geometry.block_reduce(gray, REDUCE), source.load(pair.thermal)


def shift_for(pair, rgb, thermal, al, client):
    """1枚ごとの残りのずれ ((dx, dy), 確からしさ)。client が None なら微調整しない"""
    if client is None:
        return (0.0, 0.0), 0.0
    key = tuple(al.t2v)
    if getattr(pair, "shift", (None,))[0] != key:       # 重なりの確認で求めた結果は、合成でも使う
        g = geometry.block_reduce(imageio.to_gray(rgb), REDUCE)
        dx, dy, z = client.fine_shift(g, thermal, al)
        pair.shift = (key, (dx, dy), z)
    return pair.shift[1], pair.shift[2]


class Fuser:
    """同じ位置合わせを使うペアをまとめて処理する。座標表は1回だけ作って使い回す。"""

    def __init__(self, alignment, source, crop=True, compress=True, client=None,
                 layout="stack", rgb_scale=RGB_SCALE):
        self.al, self.compress, self.client = alignment, compress, client
        self.source, self.layout, self.rgb_scale = source, layout, int(rgb_scale)
        if not 1 <= self.rgb_scale <= 256:
            raise ValueError("可視光の倍率は1〜256にしてください。")
        crop = crop or layout == "odm"
        # 微調整で最大2画素動くぶんを見込んで、内側で切り抜く
        self.window = (alignment.common_window(margin=2.5 if client else 0.5) if crop
                       else (0, 0) + tuple(alignment.vsize))
        self.crop = crop
        x0, y0, w, h = self.window
        # 座標変換は16画素おきに厳密計算し、間は線形補間する
        st = 16
        gx, gy = np.arange(0, w + st, st), np.arange(0, h + st, st)
        X, Y = np.meshgrid(gx + float(x0), gy + float(y0))
        self.grid = [a.astype(np.float32) for a in alignment.visible_to_thermal(X, Y)]
        self.step = st
        ix = np.arange(w)
        self._ix, self._fx = ix // st, ((ix % st) / st).astype(np.float32)

    def _coords(self, r0, r1):
        r = np.arange(r0, r1)
        j, f = r // self.step, ((r % self.step) / self.step).astype(np.float32)[:, None]
        out = []
        for g in self.grid:
            rows = g[j] * (1 - f) + g[j + 1] * f
            out.append(rows[:, self._ix] * (1 - self._fx) + rows[:, self._ix + 1] * self._fx)
        return out

    def sample(self, thermal, r0, r1, shift=(0.0, 0.0)):
        """出力の r0〜r1 行に対応する温度と有効範囲"""
        x, y = self._coords(r0, r1)
        x, y = x - np.float32(shift[0]), y - np.float32(shift[1])
        if self.crop:       # 切り抜き時は端の丸めだけ吸収する
            h, w = thermal.shape
            x, y = np.clip(x, 0, w - 1), np.clip(y, 0, h - 1)
        return geometry._bilinear(thermal, x, y)

    def outputs(self, stem):
        """拡張子を除いた出力パスから、できるファイルの一覧を返す"""
        return output_files(stem, self.layout, self.crop)

    def run(self, pair, stem):
        v = pair.visible
        rgb = imageio.read_rgb(v.path)
        thermal = self.source.load(pair.thermal)
        if (rgb.shape[1], rgb.shape[0]) != self.al.vsize or \
                (thermal.shape[1], thermal.shape[0]) != self.al.tsize:
            raise geometry.RegistrationError("画像サイズが位置合わせのものと違います: %s" % v.name)
        shift, z = shift_for(pair, rgb, thermal, self.al, self.client)
        x0, y0, w, h = self.window
        rgb = rgb[y0:y0 + h, x0:x0 + w]
        mask = None if self.crop else np.zeros((h, w), bool)
        stat = [np.inf, -np.inf]
        stack = self.layout == "stack"

        def blocks():
            for r in range(0, h, ROWS):
                e = min(h, r + ROWS)
                t, ok = self.sample(thermal, r, e, shift)
                dn = np.where(ok, encode_temperature(t), 0).astype(np.uint16)
                if mask is not None:
                    mask[r:e] = dn > 0
                g = t[ok & np.isfinite(t)]
                if g.size:
                    stat[0], stat[1] = min(stat[0], float(g.min())), max(stat[1], float(g.max()))
                if stack:
                    out = np.empty((e - r, w, 4), np.uint16)
                    np.multiply(rgb[r:e], self.rgb_scale, out=out[..., :3], casting="unsafe", dtype=np.uint16)
                    out[..., 3] = dn
                    yield out
                else:
                    yield dn[..., None]

        tags, exif, gps, xmp = self._metadata(v, w, h)
        files = self.outputs(stem)
        tmp = [f + ".part" for f in files]
        about = "FGThermalOrtho temp_c=DN*%g%+g nodata=0" % (T_SCALE, T_OFFSET)
        try:
            if stack:
                tags[270] = imageio.ascii_(about + " bands=R,G,B,T rgb=DN/%d" % self.rgb_scale)
                imageio.write_tiff(tmp[0], blocks(), w, h, ROWS, tags, exif, gps, xmp, 4, self.compress)
                if mask is not None:
                    imageio.write_mask_png(tmp[1], mask)
            else:
                # ODMは、同じ CaptureUUID のファイルを1回の撮影の組として扱う
                uid = uuid.uuid5(uuid.NAMESPACE_URL, "%s|%s|%s" % (v.name, pair.thermal.name, v.time)).hex
                imageio.write_jpeg(tmp[0], rgb, tags, exif, gps,
                                   meta.set_xmp(xmp, dict(BandName="RGB", CaptureUUID=uid)))
                tags[270] = imageio.ascii_(about)
                imageio.write_tiff(tmp[1], blocks(), w, h, ROWS, tags, exif, gps,
                                   meta.set_xmp(xmp, dict(BandName="LWIR", CaptureUUID=uid)), 1, self.compress)
            for a, b in zip(tmp, files):
                os.replace(a, b)
        finally:
            for a in tmp:
                if os.path.exists(a):
                    os.remove(a)
        return dict(shift=shift, z=z, tmin=stat[0], tmax=stat[1])

    @staticmethod
    def _metadata(v, w, h):
        """機種名・焦点距離・GPS・撮影時刻・姿勢(XMP)を引き継ぐ"""
        tags = {k: e for k, e in v.ifd0.items() if k in (271, 272, 282, 283, 296, 305, 306)}
        tags[274] = imageio.short(1)
        skip = {37500, 40965, 37510, 37121, 40962, 40963, 41988, 41989, 34665, 34853}
        exif = {k: e for k, e in v.exif.items() if k not in skip}
        exif[40962], exif[40963] = imageio.long_(w), imageio.long_(h)
        if v.f35 > 0:
            # 切り抜きとデジタルズームを反映した35mm換算焦点距離（内部標定の初期値になる）
            f = v.focal_px() * 43.2666 / float(np.hypot(w, h))
            exif[41989] = imageio.short(int(round(f)))
        return tags, exif, dict(v.gps), v.xmp
