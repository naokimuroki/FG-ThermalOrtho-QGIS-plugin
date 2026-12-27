# -*- coding: utf-8 -*-
"""4バンドオルソ画像 → 表面温度ラスタ（Float32, ℃）と可視光オルソ（RGBA 8bit）"""
import os

import numpy as np
from osgeo import gdal

from .fuse import RGB_SCALE, T_OFFSET, T_SCALE

NODATA = -9999.0


class SplitError(Exception):
    pass


def inspect(path, band=4):
    ds = gdal.OpenEx(path, gdal.OF_RASTER | gdal.OF_READONLY)
    if ds.RasterCount < band or band < 1:
        raise SplitError("バンドが%d個しかありません。4バンド（RGB＋温度）で書き出したオルソ画像を"
                         "指定してください。" % ds.RasterCount)
    typ = gdal.GetDataTypeName(ds.GetRasterBand(band).DataType)
    if typ not in ("UInt16", "Int32", "UInt32", "Float32", "Float64"):
        raise SplitError("温度バンドの型が %s です。温度が失われているため変換できません。"
                         "16bitのまま書き出してください（Metashapeでは Raster transform を None）。" % typ)
    v = _thumb(ds, band)
    if np.isin(v, (0, 255, 65535)).all():
        raise SplitError("バンド%dは温度ではなく透過（アルファ）のようです。オルソ画像を作るときに、"
                         "温度が失われています。" % band)
    if float(v[np.isfinite(v)].max()) <= 1.0:
        raise SplitError("バンド%dの値が0〜1に変換されています。値を変えない設定で書き出してください。" % band)
    return ds


def _thumb(ds, band, size=1024):
    """間引いて読んだバンド"""
    k = max(1.0, max(ds.RasterXSize, ds.RasterYSize) / size)
    return ds.GetRasterBand(band).ReadAsArray(buf_xsize=max(1, int(ds.RasterXSize / k)),
                                              buf_ysize=max(1, int(ds.RasterYSize / k)))


def detect_rgb_scale(ds, band=4):
    """可視光が何倍で記録されているかを値の大きさから決める"""
    if ds.GetRasterBand(band).GetDescription().strip().upper() == "LWIR":
        return 257                      # ODMは8bitを16bitへ 65535/255 倍する
    alpha = _alpha_index(ds)
    inside = _thumb(ds, alpha) > 0 if alpha and alpha != band else None
    m = 0.0
    for i in (1, 2, 3):
        v = _thumb(ds, i)
        v = v[inside] if inside is not None else v[v < 65535]
        m = max(m, float(v.max()) if v.size else 0.0)
    return 1 if m <= 260 else 10 if m <= 2600 else RGB_SCALE


def _alpha_index(ds):
    for i in range(ds.RasterCount, 0, -1):
        if ds.GetRasterBand(i).GetColorInterpretation() == gdal.GCI_AlphaBand:
            return i
    return ds.RasterCount if ds.RasterCount == 5 else 0


def split(path, temp_path="", rgb_path="", band=4, gain=1.0, offset=0.0, rgb_scale=0,
          overviews=True, progress=None, cancelled=None):
    """戻り値: 温度の統計 dict。temp_path / rgb_path は空なら作らない

    rgb_scale: 可視光の倍率。0 は自動判定
    """
    ds = inspect(path, band)
    scale = rgb_scale or detect_rgb_scale(ds, band)
    src = os.path.abspath(path)
    for p in (temp_path, rgb_path):
        if p and os.path.abspath(p) == src:
            raise SplitError("出力先に入力と同じファイルは指定できません。")
    W, H = ds.RasterXSize, ds.RasterYSize
    alpha = _alpha_index(ds)
    if alpha == band:
        alpha = 0
    opts = ["TILED=YES", "COMPRESS=DEFLATE", "BIGTIFF=IF_SAFER", "NUM_THREADS=ALL_CPUS"]
    drv = gdal.GetDriverByName("GTiff")

    def create(p, n, typ, extra):
        o = drv.Create(p, W, H, n, typ, opts + extra)
        gt = ds.GetGeoTransform(can_return_null=True)
        if gt:
            o.SetGeoTransform(gt)
        if ds.GetSpatialRef():
            o.SetSpatialRef(ds.GetSpatialRef())
        return o

    ot = create(temp_path, 1, gdal.GDT_Float32, ["PREDICTOR=3"]) if temp_path else None
    oc = create(rgb_path, 4, gdal.GDT_Byte, ["PREDICTOR=2", "PHOTOMETRIC=RGB", "ALPHA=YES"]) if rgb_path else None
    if ot:
        b = ot.GetRasterBand(1)
        b.SetNoDataValue(NODATA)
        b.SetDescription("表面温度")
        b.SetUnitType("℃")
    n, s, s2, lo, hi = 0, 0.0, 0.0, np.inf, -np.inf
    hist = np.zeros(65536, np.int64)
    rows = 512
    done = False
    try:
        for y in range(0, H, rows):
            if cancelled and cancelled():
                return None
            h = min(rows, H - y)
            dn = ds.GetRasterBand(band).ReadAsArray(0, y, W, h)
            inside = np.ones(dn.shape, bool)
            if alpha:
                inside = ds.GetRasterBand(alpha).ReadAsArray(0, y, W, h) > 0
            nd = ds.GetRasterBand(band).GetNoDataValue()
            ok = inside & (dn > 0) & (dn < 65535)     # 65535 は白背景での書き出し
            if nd is not None:
                ok &= dn != nd
            t = (dn.astype(np.float64) * T_SCALE + T_OFFSET) * gain + offset
            g = t[ok]
            if g.size:
                n += g.size
                s += g.sum()
                s2 += (g ** 2).sum()
                lo, hi = min(lo, g.min()), max(hi, g.max())
                hist += np.bincount(np.rint(dn[ok]).astype(np.int64), minlength=65536)[:65536]
            if ot:
                ot.GetRasterBand(1).WriteArray(np.where(ok, t, NODATA).astype(np.float32), 0, y)
            if oc:
                rgb = [ds.GetRasterBand(i).ReadAsArray(0, y, W, h) for i in (1, 2, 3)]
                if not alpha:
                    m = np.maximum(np.maximum(*rgb[:2]), rgb[2])
                    white = (rgb[0] == 65535) & (rgb[1] == 65535) & (rgb[2] == 65535)
                    inside = ok | ((m > 0) & ~white)
                for i, c in enumerate(rgb):
                    v = np.clip(np.rint(c.astype(np.float32) / scale), 0, 255).astype(np.uint8)
                    oc.GetRasterBand(i + 1).WriteArray(v, 0, y)
                oc.GetRasterBand(4).WriteArray(np.where(inside, 255, 0).astype(np.uint8), 0, y)
            if progress:
                progress(0.9 * (y + h) / H)
        if n == 0:
            raise SplitError("有効な温度がありません。バンド番号と書き出し設定を確認してください。")
        mean = s / n
        std = float(np.sqrt(max(0.0, s2 / n - mean ** 2)))
        if ot:
            ot.GetRasterBand(1).SetStatistics(float(lo), float(hi), float(mean), std)
        c = np.cumsum(hist) / n
        q = [(float(np.searchsorted(c, p)) * T_SCALE + T_OFFSET) * gain + offset for p in (0.02, 0.98)]
        for o, m in ((ot, "AVERAGE"), (oc, "AVERAGE")):
            if o and overviews and max(W, H) > 1024:
                o.FlushCache()
                lv, k = [], 2
                while max(W, H) / k > 256:
                    lv.append(k)
                    k *= 2
                o.BuildOverviews(m, lv)
        if progress:
            progress(1.0)
        done = True
        return dict(count=n, min=float(lo), max=float(hi), mean=float(mean), std=std,
                    p2=min(q), p98=max(q), rgb_scale=scale)
    finally:
        b = ot = oc = None
        if not done:
            for p in (temp_path, rgb_path):
                if p and os.path.exists(p):
                    os.remove(p)
