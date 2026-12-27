# -*- coding: utf-8 -*-
"""位置合わせサーバー（align.php）とのやり取り

送るのは、位置合わせに必要な縮小した白黒画像だけ。ファイル名・撮影位置・撮影日時・温度の値は送らない。
熱赤外は、画像の中の明暗（0〜255）に直してから送るので、温度には戻せない。
"""
import json
import queue
import time
import zlib
from concurrent.futures import Future

import numpy as np
from qgis.core import QgsBlockingNetworkRequest
from qgis.PyQt.QtCore import QByteArray, QUrl
from qgis.PyQt.QtNetwork import QNetworkRequest

from .geometry import Alignment, RegistrationError, block_reduce

URL = "https://forestgeo.info/ForestGeoThermal/align.php"
PRODUCT = "fg_thermal_ortho"
VISIBLE_WIDTH, THERMAL_WIDTH = 1000, 640    # 送る画像のおおよその幅
RETRY = 3

NO_SERVER = "位置合わせサーバーに接続できません。インターネット接続を確認してください。"


class Client:
    def __init__(self, code, cancelled=None):
        self.code, self.cancelled = code, cancelled or (lambda: False)

    def _post(self, action, blob=b"", retry=RETRY, **head):
        head.update(product=PRODUCT, license_code=self.code, action=action)
        body = json.dumps(head).encode("utf-8") + b"\n" + blob
        for n in range(retry):
            if n:
                time.sleep(2 * n)
            req = QNetworkRequest(QUrl(URL))
            req.setRawHeader(b"Content-Type", b"application/octet-stream")
            q = QgsBlockingNetworkRequest()
            q.post(req, QByteArray(body), True)
            try:
                d = json.loads(bytes(q.reply().content()).decode("utf-8"))
            except ValueError:
                continue            # つながらない、またはサーバーの一時的な不調
            if isinstance(d, dict) and d.get("ok") is True:
                return d
            raise RegistrationError(str((d.get("error") if isinstance(d, dict) else "") or NO_SERVER))
        raise RegistrationError(NO_SERVER)

    def estimate(self, pairs, vsize, nominal_ratio=0.0, progress=None):
        """pairs: [(縮小した可視光の輝度, 熱赤外温度), ...] から Alignment を求める。中止されたら None"""
        if not pairs:
            raise RegistrationError("位置合わせに使えるペアがありません。")
        say = progress or (lambda f: None)
        th, tw = pairs[0][1].shape
        job = self._post("start", thermal=[tw, th], visible=list(vsize), ratio=float(nominal_ratio),
                         pairs=len(pairs))["id"]
        try:
            for i, (g, t) in enumerate(pairs):
                if self.cancelled():
                    return self._close(job)
                sizes, blob = pack(g, t)
                self._post("add", blob, id=job, index=i, **sizes)
                say(0.3 * (i + 1) / len(pairs))
            while True:
                if self.cancelled():
                    return self._close(job)
                d = self._post("step", id=job)
                if d.get("result"):
                    r = d["result"]
                    return Alignment(r["t2v"], (tw, th), vsize, r["rms"], r["score"], r["pairs"])
                if d.get("progress") is None:       # 前の計算がまだ続いている
                    time.sleep(1)
                else:
                    say(0.3 + 0.7 * float(d["progress"]))
        except RegistrationError:
            self._close(job)
            raise

    def _close(self, job):
        try:
            self._post("close", retry=1, id=job)
        except RegistrationError:
            pass
        return None

    def fine_shift(self, gray, thermal, al):
        """1ペアだけの残りのずれ（熱赤外画素単位）。信頼できないときサーバーは 0 を返す"""
        sizes, blob = pack(gray, thermal)
        d = self._post("shift", blob, thermal=list(al.tsize), visible=list(al.vsize),
                       t2v=[float(v) for v in al.t2v], **sizes)
        return float(d["dx"]), float(d["dy"]), float(d["z"])


class Relay:
    """並列処理からの通信を1つのスレッドにまとめる（QGISの通信機能は、QThread でないと時間切れが働かない）"""

    def __init__(self, client):
        self.client, self.q = client, queue.Queue()

    def fine_shift(self, gray, thermal, al):
        f = Future()
        self.q.put((f, gray, thermal, al))
        return f.result()

    def serve(self, seconds=0.1):
        """届いている依頼を1件処理する"""
        try:
            f, *args = self.q.get(timeout=seconds)
        except queue.Empty:
            return
        try:
            f.set_result(self.client.fine_shift(*args))
        except Exception as e:  # noqa: BLE001 依頼したスレッドへそのまま渡す
            f.set_exception(e)


def pack(gray, thermal):
    """({g:[幅,高さ], t:[幅,高さ]}, 圧縮した8bit画像2枚)"""
    k = max(1, round(gray.shape[1] / VISIBLE_WIDTH))
    g = block_reduce(gray, k) if k > 1 else gray
    k = max(1, round(thermal.shape[1] / THERMAL_WIDTH))
    t = block_reduce(thermal, k) if k > 1 else thermal
    lo, hi = np.nanpercentile(t, [0.2, 99.8])
    t = np.nan_to_num((t - lo) / max(float(hi - lo), 1e-3) * 255)
    g, t = (np.clip(np.rint(a), 0, 255).astype(np.uint8) for a in (g, t))
    return (dict(g=[g.shape[1], g.shape[0]], t=[t.shape[1], t.shape[0]]),
            zlib.compress(g.tobytes() + t.tobytes(), 6))
