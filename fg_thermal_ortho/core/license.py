# -*- coding: utf-8 -*-
"""ライセンスコードの確認。サーバーの check.php に問い合わせ、結果を QGIS の設定に保存する"""
import json
from datetime import date, datetime, timedelta

from qgis.core import QgsBlockingNetworkRequest
from qgis.PyQt.QtCore import QByteArray, QUrl
from qgis.PyQt.QtNetwork import QNetworkRequest

URL = "https://forestgeo.info/ForestGeoThermal/check.php"
PRODUCT = "fg_thermal_ortho"
RECHECK_HOURS = 24      # この時間が過ぎたら、次に画面を開いたときに再確認する
OFFLINE_DAYS = 14       # 通信できないときに、前回の確認結果で使える日数


def normalize(code):
    return "".join(str(code or "").split()).upper()


def _age(cache):
    """前回の確認からの経過時間。記録がない・時計が戻っているときは None"""
    try:
        d = datetime.now() - datetime.fromisoformat(cache["checked"])
    except (KeyError, TypeError, ValueError):
        return None
    return d if d > timedelta(hours=-1) else None


def _expired(cache):
    try:
        return date.fromisoformat(cache["expires"]) < date.today()
    except (KeyError, TypeError, ValueError):
        return True


def valid_offline(code, cache, limit):
    age = _age(cache)
    return bool(code) and cache.get("code") == code and age is not None and age <= limit and not _expired(cache)


def is_fresh(code, cache):
    return valid_offline(code, cache, timedelta(hours=RECHECK_HOURS))


def _post(code):
    """(HTTP状態, 応答dict)。サーバーと話せなければ (0, {})"""
    req = QNetworkRequest(QUrl(URL))
    req.setRawHeader(b"Content-Type", b"application/json")
    q = QgsBlockingNetworkRequest()
    q.post(req, QByteArray(json.dumps(dict(product=PRODUCT, license_code=code)).encode("utf-8")), True)
    r = q.reply()
    try:
        status = r.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
        d = json.loads(bytes(r.content()).decode("utf-8"))
        return int(status or 0), d if isinstance(d, dict) else {}
    except (TypeError, ValueError):
        return 0, {}


def verify(code, cache):
    """戻り値: (使えるか, 画面に出す文, 保存する記録 dict)"""
    code = normalize(code)
    if not code:
        return False, "ライセンスコードを入力してください。", {}
    status, d = _post(code)
    if status == 200 and d.get("ok") is True and d.get("expires"):
        new = dict(code=code, expires=str(d["expires"]), checked=datetime.now().isoformat(timespec="seconds"))
        if not _expired(new):
            return True, describe(new), new
        return False, "ライセンスの有効期限が切れています。", {}
    if d.get("ok") is False:                # サーバーがはっきり断ったとき
        return False, str(d.get("error") or "ライセンスコードを確認できませんでした。"), {}
    if valid_offline(code, cache, timedelta(days=OFFLINE_DAYS)):
        left = OFFLINE_DAYS - _age(cache).days
        return True, "サーバーに接続できないため、前回の確認結果で使用します（あと%d日）。" % left, cache
    return False, "ライセンスサーバーに接続できません。インターネット接続を確認してください。", cache


def describe(cache):
    e = cache.get("expires", "")
    return "認証済み（無期限）" if e >= "2099" else "認証済み（有効期限 %s）" % e
