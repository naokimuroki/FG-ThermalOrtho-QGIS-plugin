# -*- coding: utf-8 -*-
"""DJI Thermal SDK 付属の dji_irp を呼び出して温度を求める（SDK本体は同梱しない）"""
import os
import platform
import shutil
import stat
import subprocess
import sys
import tempfile

import numpy as np

from .meta import MetaError, image_size, read_segments

# dji_irp が受け付ける範囲
RANGES = dict(distance=(1.0, 25.0), humidity=(20.0, 100.0), emissivity=(0.10, 1.0), reflected=(-40.0, 500.0))
OPTIONS = dict(distance="--distance", humidity="--humidity", emissivity="--emissivity", reflected="--reflection")


def find_exe(folder):
    """SDKを展開したフォルダから、このOSで動く dji_irp を探す"""
    if platform.system() == "Darwin":
        raise MetaError("DJI Thermal SDKにはMac用の実行ファイルがありません。"
                        "ペア合成はWindows版のQGISで行ってください。温度ラスタ作成はMacでも使えます。")
    if os.path.isfile(folder):
        folder = os.path.dirname(folder)
    if not folder or not os.path.isdir(folder):
        raise MetaError("「2. 温度の計算」で、DJI Thermal SDKを展開したフォルダを指定してください。")
    name = "dji_irp.exe" if os.name == "nt" else "dji_irp"
    found = [os.path.join(r, name) for r, _, fs in os.walk(folder) if name in fs]
    if not found:
        raise MetaError("%s が見つかりません。SDKのZIPを展開したフォルダを指定してください。" % name)

    def rank(p):
        q = p.replace("\\", "/").lower()
        return ("release_x64" not in q, "x64" not in q, len(q))
    exe = os.path.abspath(min(found, key=rank))
    if os.name != "nt" and not os.access(exe, os.X_OK):
        os.chmod(exe, os.stat(exe).st_mode | stat.S_IXUSR)      # ZIP展開で失われた実行権限を戻す
    return exe


def clamp(params):
    """SDKの範囲に収めた値を返す"""
    return {k: min(max(float(v), RANGES[k][0]), RANGES[k][1]) for k, v in params.items() if v is not None}


def measure(exe, path, params=None):
    """温度[℃]の float32 配列。params を省いた項目は、SDKが写真内の値を使う"""
    w, h = image_size(read_segments(path))
    tmp = tempfile.mkdtemp(prefix="fgthermal_")
    try:
        # 日本語のフォルダ名を渡さずに済むよう、作業フォルダ内の短い名前で実行する
        shutil.copyfile(path, os.path.join(tmp, "in.jpg"))
        cmd = [exe, "-s", "in.jpg", "-a", "measure", "-o", "out.raw", "--measurefmt", "float32"]
        for k, v in clamp(params or {}).items():
            cmd += [OPTIONS[k], "%g" % v]
        env = dict(os.environ)
        kw = {}
        if os.name == "nt":
            kw["creationflags"] = 0x08000000        # 黒い画面を出さない
        else:
            env["LD_LIBRARY_PATH"] = os.path.dirname(exe) + os.pathsep + env.get("LD_LIBRARY_PATH", "")
        try:
            p = subprocess.run(cmd, cwd=tmp, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, timeout=120, **kw)
        except subprocess.TimeoutExpired:
            raise MetaError("DJI Thermal SDKの処理が終わりませんでした: %s" % os.path.basename(path))
        except OSError as e:
            raise MetaError("dji_irp を起動できません: %s" % e)
        out = os.path.join(tmp, "out.raw")
        size = os.path.getsize(out) if os.path.exists(out) else 0
        if p.returncode != 0 or size != w * h * 4:
            enc = "mbcs" if sys.platform == "win32" else "utf-8"
            log = p.stdout.decode(enc, "replace").strip()[-400:]
            raise MetaError("DJI Thermal SDKで温度を計算できませんでした（終了コード %d、出力 %d バイト）: %s\n%s"
                            % (p.returncode, size, os.path.basename(path), log))
        t = np.fromfile(out, "<f4").reshape(h, w)
        if not np.isfinite(t).all() or not -100 < float(np.median(t)) < 700:
            raise MetaError("DJI Thermal SDKの出力が温度として読めません: %s" % os.path.basename(path))
        return t
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
