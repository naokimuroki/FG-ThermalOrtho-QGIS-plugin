# -*- coding: utf-8 -*-
"""画像の読み込みと、EXIF/XMP付きTIFF・JPEG、マスクPNGの書き出し"""
import io
import struct
import uuid
import zlib
from concurrent.futures import ThreadPoolExecutor

import numpy as np

try:
    from osgeo import gdal
    gdal.UseExceptions()
except ImportError:     # QGIS外での検証用
    gdal = None


def read_rgb(path):
    if gdal is None:
        from PIL import Image
        return np.asarray(Image.open(path).convert("RGB"))
    ds = gdal.OpenEx(path, gdal.OF_RASTER | gdal.OF_READONLY)
    a = ds.ReadAsArray()
    ds = None
    if a.ndim == 2:
        a = np.stack([a] * 3)
    return np.moveaxis(a[:3], 0, -1)


def read_float(path):
    ds = gdal.Open(path)
    b = ds.GetRasterBand(1)
    a = b.ReadAsArray().astype(np.float32)
    nd = b.GetNoDataValue()
    if nd is not None:
        a[a == np.float32(nd)] = np.nan
    return a


def to_gray(rgb):
    return (rgb[..., 0] * np.float32(0.299) + rgb[..., 1] * np.float32(0.587)
            + rgb[..., 2] * np.float32(0.114))


# ---------------------------------------------------------------- TIFF
def short(v):
    v = v if isinstance(v, (list, tuple)) else [v]
    return 3, len(v), struct.pack("<%dH" % len(v), *v)


def long_(v):
    v = v if isinstance(v, (list, tuple)) else [v]
    return 4, len(v), struct.pack("<%dI" % len(v), *v)


def ascii_(s):
    b = s.encode("ascii", "replace") + b"\0"
    return 2, len(b), b


def _write_ifd(f, entries):
    """IFD をファイルの現在位置に書き、その位置を返す"""
    items = []
    for tag in sorted(entries):
        typ, cnt, raw = entries[tag]
        if len(raw) > 4:
            if f.tell() % 2:
                f.write(b"\0")
            ref = struct.pack("<I", f.tell())
            f.write(raw)
        else:
            ref = raw.ljust(4, b"\0")
        items.append(struct.pack("<HHI", tag, typ, cnt) + ref)
    if f.tell() % 2:
        f.write(b"\0")
    pos = f.tell()
    f.write(struct.pack("<H", len(items)) + b"".join(items) + b"\0\0\0\0")
    return pos


def _finish_ifd(f, ifd, exif, gps):
    """EXIF・GPSを含む先頭IFDを書き、ヘッダーから参照させる"""
    ifd = dict(ifd)
    if exif:
        ifd[34665] = long_(_write_ifd(f, exif))
    if gps:
        ifd[34853] = long_(_write_ifd(f, gps))
    pos = _write_ifd(f, ifd)
    f.seek(4)
    f.write(struct.pack("<I", pos))


def write_tiff(path, blocks, width, height, rows, tags, exif, gps, xmp, bands=4, compress=True, threads=2):
    """blocks: rows 行ごとの uint16 配列 (h, width, bands) を順に返すイテレータ。bands は 4 か 1"""
    def encode(a):
        a = np.ascontiguousarray(a, dtype="<u2")
        if not compress:
            return a.tobytes()
        d = a.copy()
        d[:, 1:] -= a[:, :-1]       # 水平差分（TIFF Predictor 2）
        return zlib.compress(d.tobytes(), 3)

    with open(path, "wb") as f, ThreadPoolExecutor(threads) as ex:
        f.write(b"II*\0\0\0\0\0")
        offs, cnts = [], []
        for data in ex.map(encode, blocks):
            if f.tell() % 2:
                f.write(b"\0")
            offs.append(f.tell())
            cnts.append(len(data))
            f.write(data)
        ifd = dict(tags)
        ifd.update({
            256: long_(width), 257: long_(height), 258: short([16] * bands),
            259: short(8 if compress else 1), 262: short(2 if bands == 4 else 1), 273: long_(offs),
            277: short(bands), 278: long_(rows), 279: long_(cnts), 284: short(1),
            317: short(2 if compress else 1), 339: short([1] * bands)})
        if bands == 4:
            ifd[338] = short(0)     # 4バンド目は「透過」ではなく一般データ
        if xmp:
            ifd[700] = (1, len(xmp), xmp)
        _finish_ifd(f, ifd, exif, gps)


def write_jpeg(path, rgb, tags, exif, gps, xmp, quality=95):
    """EXIF・XMP付きの8bit JPEG"""
    h, w = rgb.shape[:2]
    if gdal is None:
        from PIL import Image
        buf = io.BytesIO()
        Image.fromarray(rgb).save(buf, "JPEG", quality=quality)
        data = buf.getvalue()
    else:
        mem = gdal.GetDriverByName("MEM").Create("", w, h, 3, gdal.GDT_Byte)
        for i in range(3):
            mem.GetRasterBand(i + 1).WriteArray(rgb[..., i])
        tmp = "/vsimem/fgthermal_%s.jpg" % uuid.uuid4().hex
        done = gdal.GetDriverByName("JPEG").CreateCopy(tmp, mem, options=["QUALITY=%d" % quality])
        del done            # 閉じて書き出しを確定させる
        f = gdal.VSIFOpenL(tmp, "rb")
        gdal.VSIFSeekL(f, 0, 2)
        n = gdal.VSIFTellL(f)
        gdal.VSIFSeekL(f, 0, 0)
        data = bytes(gdal.VSIFReadL(1, n, f))
        gdal.VSIFCloseL(f)
        for p in (tmp, tmp + ".aux.xml"):
            if gdal.VSIStatL(p) is not None:
                gdal.Unlink(p)
    b = io.BytesIO()
    b.write(b"II*\0\0\0\0\0")
    _finish_ifd(b, tags, exif, gps)
    app = b""
    for body in (b"Exif\0\0" + b.getvalue(), b"http://ns.adobe.com/xap/1.0/\0" + xmp if xmp else b""):
        if body:
            if len(body) > 65533:
                raise ValueError("写真のメタデータが大きすぎてJPEGに書けません。")
            app += b"\xff\xe1" + struct.pack(">H", len(body) + 2) + body
    with open(path, "wb") as f:
        f.write(data[:2] + app + data[2:])


def write_mask_png(path, mask):
    """0/255 のグレースケールPNG"""
    h, w = mask.shape
    raw = np.zeros((h, w + 1), np.uint8)
    raw[:, 1:] = np.where(mask, 255, 0)

    def chunk(k, d):
        return struct.pack(">I", len(d)) + k + d + struct.pack(">I", zlib.crc32(k + d) & 0xFFFFFFFF)
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(raw.tobytes(), 3)) + chunk(b"IEND", b""))
