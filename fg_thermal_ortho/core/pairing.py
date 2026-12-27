# -*- coding: utf-8 -*-
"""同一箇所・同時刻に撮影された可視光写真と熱赤外写真の対応付け"""
import math
import os

from .meta import MetaError, Photo

EXT = (".jpg", ".jpeg")


class Pair:
    def __init__(self, visible, thermal, distance, dt, note="", one_shot=False):
        self.visible, self.thermal = visible, thermal
        self.distance, self.dt, self.note = distance, dt, note
        self.ok, self.one_shot = not note, one_shot


def list_images(folder, recursive=False):
    out = []
    for root, dirs, files in os.walk(folder):
        dirs.sort()
        out += [os.path.join(root, f) for f in sorted(files)
                if f.lower().endswith(EXT) and not f.startswith(".")]
        if not recursive:
            break
    return out


def distance_m(a, b):
    if None in (a.lat, a.lon, b.lat, b.lon):
        return None
    dy = (a.lat - b.lat) * 111320.0
    dx = (a.lon - b.lon) * 111320.0 * math.cos(math.radians(a.lat))
    dz = (a.alt - b.alt) if None not in (a.alt, b.alt) else 0.0
    return math.sqrt(dx * dx + dy * dy + dz * dz)


def time_diff(a, b):
    return abs((a.time - b.time).total_seconds()) if a.time and b.time else None


def _angle(a, b):
    if a is None or b is None:
        return 0.0
    return abs((a - b + 180) % 360 - 180)


def find_pairs(folder, recursive=False, max_dist=1.0, max_dt=2.0, progress=None, cancelled=None):
    """(ペアのリスト, 相手のない写真名, 読めなかったファイル) を返す"""
    photos, errors = [], []
    files = list_images(folder, recursive)
    for i, f in enumerate(files):
        if cancelled and cancelled():
            return [], [], []
        try:
            photos.append(Photo(f))
        except (MetaError, OSError, ValueError, KeyError) as e:
            errors.append("%s: %s" % (os.path.basename(f), e))
        if progress:
            progress((i + 1) / len(files))
    vis = [p for p in photos if not p.is_thermal]
    cand = []
    for ti, t in enumerate(p for p in photos if p.is_thermal):
        for v in vis:
            if os.path.dirname(v.path) != os.path.dirname(t.path):
                continue
            d, dt = distance_m(v, t), time_diff(v, t)
            same = bool(v.seq) and v.seq == t.seq
            near = (d is not None and d <= max_dist) and (dt is not None and dt <= max_dt)
            if not near and not (same and (dt is None or dt <= 60)):
                continue
            turned = max(_angle(v.yaw, t.yaw), _angle(v.pitch, t.pitch)) > 2.0
            # 連番・時刻・向きがそろえば同じシャッター。衛星測位が不安定だと、記録位置だけ数十mずれることがある
            one_shot = same and dt == 0 and not turned and None not in (v.yaw, t.yaw)
            notes = []
            if d is None:
                notes.append("位置情報なし")
            elif d > max_dist and not one_shot:
                notes.append("位置が離れている")
            if dt is None:
                notes.append("撮影時刻なし")
            elif dt > max_dt:
                notes.append("時刻差が大きい")
            if turned:
                notes.append("カメラの向きが違う")
            zoomed = v.suffix == "Z"      # 望遠画像は、広角画像がないときだけ使う
            cand.append((bool(notes), not same, zoomed, d if d is not None else 1e9,
                         dt if dt is not None else 1e9, ti, v, t, "・".join(notes),
                         one_shot and d is not None and d > max_dist))
    cand.sort(key=lambda c: c[:6])
    used, pairs = set(), []
    for _, _, _, d, dt, _, v, t, note, one_shot in cand:
        if v.path in used or t.path in used:
            continue
        used.update((v.path, t.path))
        pairs.append(Pair(v, t, None if d == 1e9 else d, None if dt == 1e9 else dt, note, one_shot))
    pairs.sort(key=lambda p: p.visible.path)
    return pairs, [p.name for p in photos if p.path not in used], errors


def size_groups(pairs):
    """画像サイズとズーム倍率の組ごとに分ける（位置合わせは組ごとに一定）"""
    g = {}
    for p in pairs:
        v, t = p.visible, p.thermal
        g.setdefault((v.width, v.height, round(v.zoom, 2), t.width, t.height), []).append(p)
    return g
