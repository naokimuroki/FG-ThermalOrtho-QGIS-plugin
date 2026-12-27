# -*- coding: utf-8 -*-
"""JPEG / EXIF / XMP の読み取り"""
import os
import re
import struct
from datetime import datetime

import numpy as np

TYPE_SIZE = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8}


class MetaError(Exception):
    pass


def read_segments(path, header_only=True):
    """JPEG の APPn セグメントを {marker: [bytes, ...]} で返す。画像本体は読まない。"""
    out = {}
    with open(path, "rb") as f:
        if f.read(2) != b"\xff\xd8":
            raise MetaError("JPEGではありません: %s" % os.path.basename(path))
        while True:
            head = f.read(2)
            if len(head) < 2 or head[0] != 0xFF:
                break
            marker = head[1]
            if marker in (0xDA, 0xD9):
                break
            size = f.read(2)
            if len(size) < 2:
                break
            n = struct.unpack(">H", size)[0] - 2
            data = f.read(n)
            if 0xE0 <= marker <= 0xEF or 0xC0 <= marker <= 0xC2:
                out.setdefault(marker, []).append(data)
    return out


def image_size(segs):
    for m in (0xC0, 0xC1, 0xC2):
        if m in segs:
            h, w = struct.unpack(">HH", segs[m][0][1:5])
            return w, h
    return 0, 0


def _read_ifd(tiff, offset, bo):
    """IFD を {tag: (type, count, raw_bytes)} で返す（バイト順は元のまま）"""
    if offset <= 0 or offset + 2 > len(tiff):
        return {}
    n = struct.unpack(bo + "H", tiff[offset:offset + 2])[0]
    out = {}
    for i in range(n):
        p = offset + 2 + 12 * i
        if p + 12 > len(tiff):
            break
        tag, typ, cnt = struct.unpack(bo + "HHI", tiff[p:p + 8])
        size = TYPE_SIZE.get(typ, 0) * cnt
        if size == 0:
            continue
        if size <= 4:
            raw = tiff[p + 8:p + 8 + size]
        else:
            o = struct.unpack(bo + "I", tiff[p + 8:p + 12])[0]
            raw = tiff[o:o + size]
            if len(raw) < size:
                continue
        out[tag] = (typ, cnt, _to_le(raw, typ, bo))
    return out


def _to_le(raw, typ, bo):
    if bo == "<":
        return raw
    unit = {3: 2, 8: 2, 4: 4, 9: 4, 11: 4, 5: 4, 10: 4, 12: 8}.get(typ, 1)
    if unit == 1:
        return raw
    return np.frombuffer(raw, ">u%d" % unit).astype("<u%d" % unit).tobytes()


def values(entry):
    typ, cnt, raw = entry
    if typ == 2:
        return raw.split(b"\0")[0].decode("latin-1")
    fmt = {1: "B", 3: "H", 4: "I", 6: "b", 8: "h", 9: "i", 11: "f", 12: "d"}.get(typ)
    if fmt:
        v = struct.unpack("<%d%s" % (cnt, fmt), raw)
    elif typ in (5, 10):
        a = struct.unpack("<%d%s" % (cnt * 2, "I" if typ == 5 else "i"), raw)
        v = tuple(a[i] / a[i + 1] if a[i + 1] else 0.0 for i in range(0, len(a), 2))
    else:
        return raw
    return v[0] if cnt == 1 else v


def read_exif(segs):
    """(ifd0, exif_ifd, gps_ifd) を返す"""
    for s in segs.get(0xE1, []):
        if s[:6] == b"Exif\0\0":
            t = s[6:]
            bo = "<" if t[:2] == b"II" else ">"
            ifd0 = _read_ifd(t, struct.unpack(bo + "I", t[4:8])[0], bo)
            ex = _read_ifd(t, values(ifd0[34665]), bo) if 34665 in ifd0 else {}
            gps = _read_ifd(t, values(ifd0[34853]), bo) if 34853 in ifd0 else {}
            return ifd0, ex, gps
    return {}, {}, {}


def read_xmp(segs):
    head = b"http://ns.adobe.com/xap/1.0/\0"
    for s in segs.get(0xE1, []):
        if s.startswith(head):
            return s[len(head):]
    return b""


def _xmp_value(xmp, key):
    m = re.search(key.encode() + rb'\s*=\s*"([^"]*)"', xmp)
    if not m:
        m = re.search(rb"<[\w-]+:" + key.encode() + rb">([^<]*)<", xmp)
    return m.group(1).decode("utf-8", "replace") if m else ""


def set_xmp(xmp, values_):
    """XMP の最初の rdf:Description に Camera:名前="値" を書き込む（あれば置き換える）"""
    ns = b'xmlns:Camera="http://pix4d.com/camera/1.0"'
    m = re.search(rb"<rdf:Description\b", xmp)
    if not m or b"<x:xmpmeta" not in xmp:
        xmp = (b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/'
               b'22-rdf-syntax-ns#"><rdf:Description rdf:about=""></rdf:Description></rdf:RDF></x:xmpmeta>')
        m = re.search(rb"<rdf:Description\b", xmp)
    for k in values_:
        xmp = re.sub(rb'\s+Camera:' + k.encode() + rb'\s*=\s*"[^"]*"', b"", xmp)
    add = b"" if b"xmlns:Camera=" in xmp else b" " + ns
    add += b"".join(b' Camera:%s="%s"' % (k.encode(), v.encode()) for k, v in values_.items())
    return xmp[:m.end()] + add + xmp[m.end():]


def _num(s):
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


class Photo:
    """1枚の写真のメタデータ"""

    def __init__(self, path):
        self.path = path
        self.name = os.path.basename(path)
        segs = read_segments(path)
        self.width, self.height = image_size(segs)
        self.ifd0, self.exif, self.gps = read_exif(segs)
        self.xmp = read_xmp(segs)
        x = lambda k: _xmp_value(self.xmp, k)
        self.source = x("ImageSource")
        self.model = values(self.ifd0[272]).strip() if 272 in self.ifd0 else ""
        self.lat, self.lon = _num(x("GpsLatitude")), _num(x("GpsLongitude"))
        if self.lon is None:
            self.lon = _num(x("GpsLongtitude"))   # 旧機種の綴り
        self.alt = _num(x("AbsoluteAltitude"))
        self.yaw, self.pitch = _num(x("GimbalYawDegree")), _num(x("GimbalPitchDegree"))
        self.time = None
        if 36867 in self.exif:
            try:
                self.time = datetime.strptime(values(self.exif[36867]), "%Y:%m:%d %H:%M:%S")
            except ValueError:
                pass
        if self.lat is None and 2 in self.gps and 4 in self.gps:
            d, m, s = values(self.gps[2])
            self.lat = (d + m / 60 + s / 3600) * (-1 if values(self.gps.get(1, (2, 1, b"N"))) == "S" else 1)
            d, m, s = values(self.gps[4])
            self.lon = (d + m / 60 + s / 3600) * (-1 if values(self.gps.get(3, (2, 1, b"E"))) == "W" else 1)
        self.f35 = float(values(self.exif[41989])) if 41989 in self.exif else 0.0
        z = float(values(self.exif[41988])) if 41988 in self.exif else 1.0
        self.zoom = z if z > 0 else 1.0
        n = self.width * self.height * 2
        self.has_raw = bool(n) and sum(len(s) for s in segs.get(0xE3, [])) >= n
        stem = os.path.splitext(self.name)[0].upper()
        self.is_thermal = ("INFRARED" in self.source.upper() or "THERMAL" in self.source.upper()
                           or self.has_raw or stem.endswith("_T"))
        m = re.search(r"_(\d{3,5})_[A-Z]+$", stem)
        self.seq = m.group(1) if m else ""
        self.suffix = stem.rsplit("_", 1)[-1]

    def focal_px(self):
        """35mm換算焦点距離（対角基準）とデジタルズーム倍率から求めた、おおよその焦点距離[px]"""
        if self.f35 <= 0:
            return 0.0
        return self.f35 * self.zoom / 43.2666 * float(np.hypot(self.width, self.height))


def recorded_conditions(path):
    """写真に記録された測定条件 dict（distance, emissivity, humidity[%], reflected）。読めなければ None"""
    a = b"".join(read_segments(path).get(0xE4, []))
    if a[4:8] != b"iirp" or len(a) < 52:
        return None
    _, d, e, h, r = struct.unpack("<5f", a[32:52])
    if 0 <= d <= 5000 and 0.05 <= e <= 1.0 and 0 <= h <= 1.0 and -100 < r < 600:
        return dict(distance=d, emissivity=e, humidity=h * 100, reflected=r)
    return None
